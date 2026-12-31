#!/usr/bin/env python3
"""结构化计划真源解析与规划期静态校验（⚙ plan_ir）。

支持 plan.json 零外部硬依赖解析与 plan.yaml 透明归一化，机判顶层结构、
症状三件与禁被测 mock 锚、叶级症状溯源、三锚一致与非测试消费者锚、
契约表合法性及展开后叶级依赖图无环 DAG，并提供确定性语义哈希。
"""
from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import math
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from verdict import fail, ok  # noqa: E402
import discovery_engine  # noqa: E402

MODEL_BINDING_SCHEMA_VERSION = 1
NON_SEMANTIC_PRESENTATION_KEYS = (
    "presentation",
    "formatting",
    "visual_preset",
    "theme",
    "style",
    "layout",
    "css_class",
    "display_order",
    "updated_at",
    "recorded_at",
    "render_options",
)
_NON_SEMANTIC_PRESENTATION_KEY_SET = frozenset(NON_SEMANTIC_PRESENTATION_KEYS)
_MODEL_BINDING_BLOCKER_KEYS = (
    "unresolved_conflicts",
    "pending_research_merges",
    "blocking_questions",
    "stale_confirmations",
)


class PlanCompilationBlockedError(ValueError):
    """协同状态或候选存在未解决阻断项时拒绝编译执行计划。"""

    def __init__(
        self,
        message: str,
        *,
        blockers: list[dict] | None = None,
        actions: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.blockers: list[dict] = copy.deepcopy(blockers) if blockers is not None else []
        self.actions: dict = copy.deepcopy(actions) if isinstance(actions, dict) else {}


def _strip_presentation_keys(value):
    if isinstance(value, dict):
        return {
            str(k): _strip_presentation_keys(v)
            for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
            if str(k) not in _NON_SEMANTIC_PRESENTATION_KEY_SET
        }
    if isinstance(value, list):
        return [_strip_presentation_keys(item) for item in value]
    return copy.deepcopy(value)


def compute_delta_digest(delta: dict) -> str:
    """对规范化且剥离纯排版/时间戳字段的模型增量计算确定性 SHA-256 hex。"""
    if delta is None:
        cleaned = {}
    elif isinstance(delta, dict):
        cleaned = _strip_presentation_keys(delta)
    else:
        raise ValueError("model_delta 必须为 dict")
    encoded = json.dumps(cleaned, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _normalize_decision_entry(item: dict) -> dict:
    cleaned = _strip_presentation_keys(item)
    did = str(cleaned.get("id") or "").strip()
    title = str(cleaned.get("title") or "").strip()
    choice = cleaned.get("choice")
    raw_deps = cleaned.get("dependency_versions")
    if isinstance(raw_deps, dict):
        dep_versions = {str(k): str(v) for k, v in sorted(raw_deps.items(), key=lambda kv: str(kv[0]))}
    else:
        dep_versions = {}
    raw_sha = cleaned.get("content_sha256")
    if isinstance(raw_sha, str) and raw_sha.strip():
        content_sha = raw_sha.strip()
    else:
        content_sha = discovery_engine.compute_content_sha256(
            {"id": did, "title": title, "choice": choice}
        )
    return {
        "id": did,
        "title": title,
        "choice": choice,
        "content_sha256": content_sha,
        "dependency_versions": dep_versions,
    }


def normalize_model_binding(raw: dict) -> dict:
    """规范化 model_binding，剥离纯排版/时间戳字段但保留显式声明的摘要与阻断状态。"""
    if not isinstance(raw, dict):
        raise ValueError("model_binding 必须为 dict")
    cleaned = _strip_presentation_keys(raw)

    raw_ver = cleaned.get("schema_version", MODEL_BINDING_SCHEMA_VERSION)
    if isinstance(raw_ver, bool):
        raise ValueError(f"model_binding.schema_version 非法: {raw_ver!r}")
    if not isinstance(raw_ver, int):
        try:
            schema_version = int(raw_ver)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"model_binding.schema_version 非法: {raw_ver!r}") from exc
    else:
        schema_version = raw_ver

    base_revision = str(cleaned.get("base_revision") or "").strip()
    raw_selected = cleaned.get("selected_candidate")
    selected_candidate = (
        raw_selected.strip()
        if isinstance(raw_selected, str) and raw_selected.strip()
        else None
    )
    target_revision = str(cleaned.get("target_revision") or "").strip()

    raw_delta = cleaned.get("model_delta")
    if raw_delta is None:
        model_delta = {}
    elif isinstance(raw_delta, dict):
        model_delta = _strip_presentation_keys(raw_delta)
    else:
        raise ValueError("model_binding.model_delta 必须为 dict")

    if "delta_digest" not in raw or raw.get("delta_digest") is None:
        delta_digest = compute_delta_digest(model_delta)
    elif isinstance(raw.get("delta_digest"), str):
        delta_digest = raw["delta_digest"].strip()
    else:
        raise ValueError("model_binding.delta_digest 必须为字符串")

    raw_decisions = cleaned.get("high_level_decisions")
    if raw_decisions is None:
        high_level_decisions = []
    elif isinstance(raw_decisions, list):
        high_level_decisions = []
        for entry in raw_decisions:
            if not isinstance(entry, dict):
                raise ValueError("model_binding.high_level_decisions 元素必须为 dict")
            high_level_decisions.append(_normalize_decision_entry(entry))
        high_level_decisions.sort(key=lambda d: (d["id"], d["title"], d["content_sha256"]))
    else:
        raise ValueError("model_binding.high_level_decisions 必须为 list")

    raw_confirmed = cleaned.get("confirmed_targets")
    if raw_confirmed is None:
        confirmed_targets = {}
    elif isinstance(raw_confirmed, dict):
        confirmed_targets = {
            str(k): _strip_presentation_keys(v)
            for k, v in sorted(raw_confirmed.items(), key=lambda kv: str(kv[0]))
        }
    else:
        raise ValueError("model_binding.confirmed_targets 必须为 dict")

    normalized = {
        "schema_version": schema_version,
        "base_revision": base_revision,
        "selected_candidate": selected_candidate,
        "target_revision": target_revision,
        "delta_digest": delta_digest,
        "model_delta": model_delta,
        "high_level_decisions": high_level_decisions,
        "confirmed_targets": confirmed_targets,
    }
    for bkey in _MODEL_BINDING_BLOCKER_KEYS:
        if bkey in cleaned:
            normalized[bkey] = copy.deepcopy(cleaned[bkey])
    return normalized


def plan_model_binding_of(plan: dict) -> dict | None:
    """若计划含 model_binding 则返回规范化副本，否则返回 None。"""
    if isinstance(plan, dict) and isinstance(plan.get("model_binding"), dict):
        return normalize_model_binding(plan["model_binding"])
    return None


def _locked_model_binding_view(mb: dict) -> dict:
    return {
        "schema_version": mb["schema_version"],
        "base_revision": mb["base_revision"],
        "selected_candidate": mb["selected_candidate"],
        "target_revision": mb["target_revision"],
        "delta_digest": mb["delta_digest"],
        "model_delta": mb["model_delta"],
        "high_level_decisions": mb["high_level_decisions"],
        "confirmed_targets": mb["confirmed_targets"],
    }


def _check_model_binding(raw_mb, lines: list[str]) -> int:
    if not isinstance(raw_mb, dict):
        return fail(lines, "plan:模型绑定摘要不匹配: model_binding 必须为对象", "plan:契约字段非法")
    try:
        mb = normalize_model_binding(raw_mb)
    except ValueError as exc:
        return fail(lines, f"plan:模型绑定摘要不匹配: {exc}", "plan:契约字段非法")

    bad = 0
    if not mb["base_revision"]:
        bad += fail(lines, "plan:模型绑定摘要不匹配: 缺少 base_revision", "plan:契约字段非法")

    expected_digest = compute_delta_digest(mb["model_delta"])
    if mb["delta_digest"] != expected_digest:
        bad += fail(
            lines,
            f"plan:模型绑定摘要不匹配: 声明={mb['delta_digest']} 实算={expected_digest}",
            "plan:契约字段非法",
        )

    active_blockers = [
        f"{bkey}={len(mb[bkey]) if isinstance(mb[bkey], (list, dict)) else 1}"
        for bkey in _MODEL_BINDING_BLOCKER_KEYS
        if mb.get(bkey)
    ]
    if active_blockers:
        bad += fail(
            lines,
            f"plan:模型绑定存在未解决阻断项: {', '.join(active_blockers)}",
            "plan:契约字段非法",
        )
    return bad

_TOP_STR_KEYS = ("change", "why")
_TOP_DICT_KEYS = ("symptom", "architecture")
_TOP_LIST_KEYS = ("adrs", "contracts", "domains")
_VALID_OPS = frozenset({"add", "modify", "remove", "keep"})
_VALID_OWNERSHIP_KINDS = frozenset({"authority", "projection"})
_BRIEF_SKIP_KEYS = frozenset({
    "id",
    "adr_id",
    "diagram_ref",
    "focus_id",
    "change",
    "leaves",
    "leaf",
    "diagram_kind",
    "from",
    "to",
})
_RET_TYPE_PART = (
    r"[A-Za-z_][A-Za-z0-9_.]*(?:\[[A-Za-z0-9_., |\[\]]+\])?"
    r"(?:\s*\|\s*[A-Za-z_][A-Za-z0-9_.]*(?:\[[A-Za-z0-9_., |\[\]]+\])?)*"
)
_CODE_DEF_RE = re.compile(
    rf"(?<![A-Za-z0-9_])def\s+[A-Za-z_]\w*\s*\([^()\n]*\)(?:\s*->\s*{_RET_TYPE_PART})?"
)
_CODE_TYPED_SIG_RE = re.compile(
    rf"[A-Za-z_][A-Za-z0-9_.]*\([^()\n]*:\s*[^()\n]+\)(?:\s*->\s*{_RET_TYPE_PART})?"
)
_CODE_RET_ARROW_RE = re.compile(rf"\)\s*->\s*{_RET_TYPE_PART}")
_CODING_KV_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:id|op|path_prefix|breaking|signature|symbols|leaves|"
    r"owner|derived_from|invalidated_by|rebuilt_by|failure_post|"
    r"branch_before|branch_after|shared_prefix)\s*=\s*[^\s,;|，；）)]*"
)
_SRC_DIR_PATH_RE = re.compile(
    r"(?:[A-Za-z0-9_.-]+[/\\])+[A-Za-z0-9_.-]+\."
    r"(?:py|ts|tsx|js|mjs|go|rs|java|sh|tsv|yaml|yml|json|html|css)(?![A-Za-z0-9_])"
)
_SRC_BARE_FILE_RE = re.compile(
    r"(?<![A-Za-z0-9_./\\-])[A-Za-z0-9_-]+\."
    r"(?:py|ts|tsx|js|mjs|go|rs|java|sh|tsv|yaml|yml)(?![A-Za-z0-9_])"
)
_LEAF_REF_RE = re.compile(
    r"(?<![A-Za-z0-9_-])\d{2}-[A-Za-z0-9_-]+#\d{2}\.\d+(?![A-Za-z0-9_])"
)
_MECHANICAL_TITLE_RE = re.compile(
    r"^(?:核心机制|机制|步骤|阶段|方案|备选|模块|组件)\s*[0-9一二三四五六七八九十A-Za-z]+$"
)
_SEMANTIC_COLON_SPLIT_RE = re.compile(r"^([^：:]{2,16})[：:](.+)$")
_SEMANTIC_FORK_RE = re.compile(r"围绕关键分叉点「([^」]+)」")
_SEMANTIC_SWITCH_RE = re.compile(r"由「[^」]*」切换为「([^」]+)」")
_SEMANTIC_TRANSITION_RE = re.compile(r"由\s*[^\s经]+\s*经「([^」]+)」迁至\s*[^\s：:；;]+")
_SEMANTIC_LEAD_FILLER_RE = re.compile(
    r"^(?:当|在|通过|若|如果|为了|对于|根据|针对|基于|并且|同时|以及|新开|重建|当前|任意时刻)\s*"
)
_STATE_EXACT_ZH = {
    "BRIEF_VALIDATING": "简报校验态",
    "BRIEF_REJECTED": "校验拒绝态",
    "FOUR_ACT_READY_TO_SIGN": "四幕待签态",
    "DRAFT_CRITIQUE_ACTIVE": "批注草稿态",
    "FEEDBACK_PERSISTED": "反馈落盘态",
    "SIGNED_LOCKED": "已签锁定态",
    "EMPTY": "初始空态",
    "POPULATED": "已写入态",
    "REJECTED": "异常拒绝态",
    "PENDING": "待处理态",
    "READY": "就绪待办态",
    "RUNNING": "执行运行态",
    "DONE": "已完成态",
    "FAILED": "执行失败态",
    "ERROR": "异常中断态",
    "CANCELLED": "已取消态",
    "EXPIRED": "已过期态",
}
_STATE_TOKEN_ZH = {
    "brief": "简报",
    "validating": "校验",
    "validate": "校验",
    "validation": "校验",
    "ready": "待签",
    "sign": "签",
    "signed": "已签",
    "lock": "锁",
    "locked": "锁定",
    "draft": "草稿",
    "critique": "批注",
    "review": "审阅",
    "active": "活跃",
    "feedback": "反馈",
    "persisted": "落盘",
    "persist": "落盘",
    "rejected": "拒绝",
    "reject": "拒绝",
    "empty": "空",
    "populated": "已写",
    "dirty": "脏写",
    "clean": "干净",
    "pending": "待办",
    "waiting": "等待",
    "wait": "等待",
    "running": "运行",
    "done": "完成",
    "complete": "完成",
    "completed": "完成",
    "failed": "失败",
    "fail": "失败",
    "error": "异常",
    "abort": "中止",
    "cancel": "取消",
    "cancelled": "取消",
    "expired": "过期",
    "init": "初始",
    "initial": "初始",
    "idle": "空闲",
    "open": "打开",
    "closed": "关闭",
    "four": "四幕",
    "act": "",
    "to": "",
    "and": "",
    "or": "",
    "the": "",
    "in": "",
    "of": "",
    "state": "",
}
_TECH_PROPER_NOUN_ALLOWLIST = frozenset({
    "node.js",
    "next.js",
    "vue.js",
    "nuxt.js",
    "react.js",
    "three.js",
    "d3.js",
    "chart.js",
    "express.js",
    "nest.js",
    "vite.js",
    "bun.js",
    "deno.js",
    "electron.js",
    "nw.js",
    "solid.js",
    "alpine.js",
    "ember.js",
    "backbone.js",
    "highlight.js",
    "mermaid.js",
    "popper.js",
    "day.js",
    "moment.js",
    "fuse.js",
    "driver.js",
    "cytoscape.js",
    "sigma.js",
    "echarts.js",
    "p5.js",
})


def _is_allowed_tech_proper_noun(token: str) -> bool:
    if not token or "/" in token or "\\" in token:
        return False
    return token.lower() in _TECH_PROPER_NOUN_ALLOWLIST


def _strip_bare_file_noise(match: re.Match) -> str:
    hit = match.group(0)
    return hit if _is_allowed_tech_proper_noun(hit) else " "


_PROJ_PAREN_RULE_CODE_RE = re.compile(r"[（(]\s*plan:[^()（）\s]+\s*[）)]")
_PROJ_RULE_CODE_RE = re.compile(r"(?<![A-Za-z0-9_])plan:[^\s,;|，；。、）)]+")
_PROJ_STATE_ARROW_RE = re.compile(
    r"(?<![A-Za-z0-9_])[A-Z][A-Z0-9_]{2,}(?:\s*(?:->|→)\s*[A-Z][A-Z0-9_]{2,})+"
)
_PROJ_UPPER_CONST_RE = re.compile(
    r"(?<![A-Za-z0-9_])[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?![A-Za-z0-9_])"
)
_PROJ_EXACT_STATE_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    + "|".join(re.escape(k) for k in sorted(_STATE_EXACT_ZH, key=len, reverse=True))
    + r")(?![A-Za-z0-9_])"
)
_PROJ_MACHINE_TAG_RE = re.compile(
    r"(?:磁盘|内存|重试)\s*[：:]|(?<![A-Za-z0-9_])(?:DISK|MEM|RETRY)(?![A-Za-z0-9_])\s*[：:]?"
)

_BRIEF_NOISE_PATTERNS = (
    (
        "源码文件路径",
        re.compile(
            r"[A-Za-z0-9_./\\-]+\.(?:py|ts|tsx|js|mjs|go|rs|java|sh|tsv|yaml|yml)(?![A-Za-z0-9_])"
        ),
    ),
    ("函数定义签名", re.compile(r"(?<![A-Za-z0-9_])def\s+[A-Za-z_]\w*\s*\(")),
    (
        "函数类型签名",
        re.compile(
            rf"[A-Za-z_][A-Za-z0-9_.]*\([^()\n]*:\s*[\w\[\]| ,.]+\)\s*(?:->\s*{_RET_TYPE_PART})?"
        ),
    ),
    ("返回值类型标注", _CODE_RET_ARROW_RE),
    (
        "机器键值串",
        re.compile(
            r"(?<![A-Za-z0-9_])(?:id|op|path_prefix|breaking|signature|symbols|leaves|"
            r"owner|derived_from|invalidated_by|rebuilt_by|failure_post|"
            r"branch_before|branch_after|shared_prefix)\s*="
        ),
    ),
    ("内部叶编号", _LEAF_REF_RE),
)


def strip_coding_noise(text: str) -> str:
    """确定性剥离字符串中的代码路径、函数签名、机器键值与叶号噪音并规整空白。"""
    if not isinstance(text, str):
        text = str(text or "")
    cleaned = text
    # 先剥函数签名再剥机器键值，避免 signature=fn(a: str) -> int 在空格处截断残留参数片段。
    cleaned = _CODE_DEF_RE.sub(" ", cleaned)
    cleaned = _CODE_TYPED_SIG_RE.sub(" ", cleaned)
    cleaned = _CODE_RET_ARROW_RE.sub(" ", cleaned)
    cleaned = _CODING_KV_RE.sub(" ", cleaned)
    cleaned = _SRC_DIR_PATH_RE.sub(" ", cleaned)
    cleaned = _SRC_BARE_FILE_RE.sub(_strip_bare_file_noise, cleaned)
    cleaned = _LEAF_REF_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\(\s*\)|（\s*）", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"([|;/；，,、])\s*(?:[|;/；，,、]\s*)+", r"\1 ", cleaned)
    cleaned = re.sub(r"^[\s|;/：:，,、-]+|[\s|;/：:，,、-]+$", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _sanitize_projected_mechanism_text(text: str) -> str:
    """剥离自动投影机制文案中的编码噪音、状态枚举箭头/常量、三态标签与内部规则码。"""
    cleaned = strip_coding_noise(text)
    if not cleaned:
        return ""
    cleaned = _PROJ_PAREN_RULE_CODE_RE.sub(" ", cleaned)
    cleaned = _PROJ_RULE_CODE_RE.sub(" ", cleaned)
    cleaned = _PROJ_STATE_ARROW_RE.sub(" ", cleaned)
    cleaned = _PROJ_UPPER_CONST_RE.sub(" ", cleaned)
    cleaned = _PROJ_EXACT_STATE_RE.sub(" ", cleaned)
    cleaned = _PROJ_MACHINE_TAG_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\(\s*\)|（\s*）", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"([|;/；，,、])\s*(?:[|;/；，,、]\s*)+", r"\1 ", cleaned)
    cleaned = re.sub(r"^[\s|;/：:，,、-]+|[\s|;/：:，,、-]+$", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()
_CONTRACT_DEFAULTS = (
    ("witness", "test"),
    ("leaf", "-"),
    ("test", "-"),
    ("command", "-"),
    ("red_log", "-"),
    ("mutation", "-"),
    ("require", "-"),
    ("forbid", "-"),
)
_MOCK_IDENT_NAMES = frozenset({"MagicMock", "patch", "monkeypatch"})
_MOCK_ATTR_NAMES = frozenset({"mock", "MagicMock", "patch", "monkeypatch"})
_MOCK_REGEX = re.compile(r"\b(unittest\.mock|MagicMock|monkeypatch|patch|mock)\b")
_TEST_FILE_EXTS = ("_test.py", "_test.go", ".spec.ts", ".test.ts")
_TEST_TOUCH_EXTS = (
    "_test.py",
    "_test.go",
    "_test.rs",
    ".spec.ts",
    ".test.ts",
    ".spec.js",
    ".test.js",
)


def is_v3_plan(plan: dict) -> bool:
    """判断计划是否为 Plan IR v3 结构。"""
    if not isinstance(plan, dict):
        return False
    if plan.get("schema_version") in (3, "3", "v3"):
        return True
    if "expected_breaks" in plan:
        return True
    symptom = plan.get("symptom")
    return isinstance(symptom, dict) and "witness_script" in symptom


def leaf_weight(leaf: dict) -> float:
    """返回叶任务正权重，缺失或非法时回退 1.0。"""
    if not isinstance(leaf, dict):
        return 1.0
    raw = leaf.get("weight", 1.0)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return 1.0
    val = float(raw)
    if not math.isfinite(val) or val <= 0:
        return 1.0
    return val


def _is_nonempty_str(val) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _is_nonempty_str_list(val) -> bool:
    return isinstance(val, list) and len(val) > 0 and all(_is_nonempty_str(x) for x in val)


def _norm_list_field(obj: dict, key: str) -> None:
    if key in obj and obj[key] is None:
        obj[key] = []


def normalize_plan(raw: dict) -> dict:
    """补齐计划结构中的可选默认值并保持原有列表业务顺序，不修改入参。"""
    if not isinstance(raw, dict):
        raise ValueError("计划根对象必须为 dict")
    plan = copy.deepcopy(raw)

    adrs = plan.get("adrs")
    if isinstance(adrs, list):
        for adr in adrs:
            if isinstance(adr, dict):
                _norm_list_field(adr, "rejected_alternatives")
                _norm_list_field(adr, "leaves")

    arch = plan.get("architecture")
    if isinstance(arch, dict):
        for key in ("modules", "edges", "forbidden_edges", "state_ownership"):
            if arch.get(key) is None and (key in arch or key in ("edges", "forbidden_edges")):
                arch[key] = []
        modules = arch.get("modules")
        if isinstance(modules, list):
            for mod in modules:
                if not isinstance(mod, dict):
                    continue
                _norm_list_field(mod, "leaves")
                _norm_list_field(mod, "ports")
                if isinstance(mod.get("ports"), list):
                    for port in mod["ports"]:
                        if isinstance(port, dict):
                            _norm_list_field(port, "leaves")
        for col in ("edges", "state_ownership"):
            items = arch.get(col)
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        _norm_list_field(item, "leaves")

    core_logic = plan.get("core_logic")
    if isinstance(core_logic, dict):
        if core_logic.get("sequences") is None:
            core_logic["sequences"] = []
        if core_logic.get("state_machines") is None:
            core_logic["state_machines"] = []
        seqs = core_logic.get("sequences")
        if isinstance(seqs, list):
            for seq in seqs:
                if not isinstance(seq, dict):
                    continue
                _norm_list_field(seq, "shared_prefix")
                _norm_list_field(seq, "shared_suffix")
                _norm_list_field(seq, "leaves")
        sms = core_logic.get("state_machines")
        if isinstance(sms, list):
            for sm in sms:
                if not isinstance(sm, dict):
                    continue
                trs = sm.get("transitions")
                if isinstance(trs, list):
                    for tr in trs:
                        if isinstance(tr, dict):
                            _norm_list_field(tr, "leaves")

    contracts = plan.get("contracts")
    if isinstance(contracts, list):
        for item in contracts:
            if isinstance(item, dict):
                for key, default in _CONTRACT_DEFAULTS:
                    item.setdefault(key, default)

    domains = plan.get("domains")
    if isinstance(domains, list):
        for dom in domains:
            if not isinstance(dom, dict):
                continue
            if dom.get("depends_on") is None:
                dom["depends_on"] = []
            leaves = dom.get("leaves")
            if leaves is None:
                dom["leaves"] = []
                leaves = dom["leaves"]
            if isinstance(leaves, list):
                for leaf in leaves:
                    if not isinstance(leaf, dict):
                        continue
                    if leaf.get("depends_on") is None:
                        leaf["depends_on"] = []
                    anchors = leaf.get("anchors")
                    if isinstance(anchors, dict):
                        if anchors.get("pos") is None:
                            anchors["pos"] = []
                        if anchors.get("neg") is None:
                            anchors["neg"] = []

    f_gates = plan.get("f_gates")
    if f_gates is None or "f_gates" not in plan:
        plan["f_gates"] = {"allowed_roots": []}
    elif isinstance(f_gates, dict):
        f_gates.setdefault("allowed_roots", [])

    if is_v3_plan(plan):
        plan["schema_version"] = 3
        if plan.get("expected_breaks") is None:
            plan["expected_breaks"] = []
        plan["allow_test_touches"] = bool(plan.get("allow_test_touches", False))

        symptom = plan.get("symptom")
        if isinstance(symptom, dict) and symptom.get("witness_script") is None:
            symptom["witness_script"] = "harness/symptom_witness"

        if isinstance(domains, list):
            for dom in domains:
                if not isinstance(dom, dict):
                    continue
                leaves = dom.get("leaves")
                if not isinstance(leaves, list):
                    continue
                for leaf in leaves:
                    if not isinstance(leaf, dict):
                        continue
                    leaf.setdefault("depends_on", [])
                    if leaf.get("atomic_reason") is None:
                        leaf["atomic_reason"] = ""
                    raw_w = leaf.get("weight")
                    est = leaf.get("estimated_lines")
                    if "weight" in leaf and isinstance(raw_w, (int, float)) and not isinstance(raw_w, bool):
                        leaf["weight"] = float(raw_w)
                    elif isinstance(est, (int, float)) and not isinstance(est, bool) and est > 0:
                        leaf["weight"] = round(max(0.2, float(est) / 25.0), 3)
                    else:
                        leaf["weight"] = 1.0
                    if leaf.get("verify") is None:
                        leaf["verify"] = "harness/wo_verify"
                    if leaf.get("anchors") is None:
                        leaf["anchors"] = {"pos": [], "neg": [], "consumer": ""}
                    elif isinstance(leaf["anchors"], dict):
                        leaf["anchors"].setdefault("pos", [])
                        leaf["anchors"].setdefault("neg", [])
                        if leaf["anchors"].get("consumer") is None:
                            leaf["anchors"]["consumer"] = ""

    if "core_suite" in plan and isinstance(plan.get("core_suite"), dict):
        cs = plan["core_suite"]
        raw_op = cs.get("op")
        if raw_op is None or (isinstance(raw_op, str) and not raw_op.strip()):
            cs["op"] = "add"
        elif isinstance(raw_op, str):
            cs["op"] = raw_op.strip()
        if "runner_command" not in cs or cs.get("runner_command") is None:
            cs["runner_command"] = ""
        elif isinstance(cs.get("runner_command"), str):
            cs["runner_command"] = cs["runner_command"].strip()
        for list_key in ("case_paths", "ci_manifests", "ci_match_tokens", "leaves"):
            if list_key not in cs or cs.get(list_key) is None:
                cs[list_key] = []
        if "waive_orphan_golden_reason" not in cs or cs.get("waive_orphan_golden_reason") is None:
            cs["waive_orphan_golden_reason"] = ""
        elif isinstance(cs.get("waive_orphan_golden_reason"), str):
            cs["waive_orphan_golden_reason"] = cs["waive_orphan_golden_reason"].strip()
        if "min_mutation_kill_rate" not in cs:
            cs["min_mutation_kill_rate"] = None
        else:
            raw_rate = cs.get("min_mutation_kill_rate")
            if not isinstance(raw_rate, bool) and isinstance(raw_rate, (int, float)):
                cs["min_mutation_kill_rate"] = float(raw_rate)

    if "model_binding" in plan and isinstance(plan.get("model_binding"), dict):
        plan["model_binding"] = normalize_model_binding(plan["model_binding"])

    return plan


def _load_json_file(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"plan JSON 根对象必须为 dict: {path}")
    return data


def _yaml_strip_inline_comment(text: str) -> str:
    in_s = False
    in_d = False
    esc = False
    for idx, ch in enumerate(text):
        if in_d:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_d = False
            continue
        if in_s:
            if ch == "'":
                in_s = False
            continue
        if ch == '"':
            in_d = True
        elif ch == "'":
            in_s = True
        elif ch == "#" and (idx == 0 or text[idx - 1] in (" ", "\t")):
            return text[:idx].rstrip()
    return text.rstrip()


def _yaml_find_colon(text: str) -> int:
    in_s = False
    in_d = False
    esc = False
    depth = 0
    for idx, ch in enumerate(text):
        if in_d:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_d = False
            continue
        if in_s:
            if ch == "'":
                in_s = False
            continue
        if ch == '"':
            in_d = True
        elif ch == "'":
            in_s = True
        elif ch in ("[", "{"):
            depth += 1
        elif ch in ("]", "}"):
            depth = max(0, depth - 1)
        elif ch == ":" and depth == 0:
            if idx + 1 == len(text) or text[idx + 1] in (" ", "\t"):
                return idx
    return -1


def _yaml_split_flow(inner: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    in_s = False
    in_d = False
    esc = False
    depth = 0
    for ch in inner:
        if in_d:
            cur.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_d = False
            continue
        if in_s:
            cur.append(ch)
            if ch == "'":
                in_s = False
            continue
        if ch == '"':
            in_d = True
            cur.append(ch)
        elif ch == "'":
            in_s = True
            cur.append(ch)
        elif ch in ("[", "{"):
            depth += 1
            cur.append(ch)
        elif ch in ("]", "}"):
            depth -= 1
            if depth < 0:
                raise ValueError(f"YAML flow 括号不匹配: {inner!r}")
            cur.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if in_s or in_d or depth != 0:
        raise ValueError(f"YAML flow 语法未闭合: {inner!r}")
    tail = "".join(cur).strip()
    if tail or parts:
        if tail:
            parts.append(tail)
    return parts


def _yaml_parse_scalar(raw: str, *, is_key: bool = False):
    s = raw.strip()
    if not s:
        return None
    if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        return s[1:-1].replace("''", "'")
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        try:
            return json.loads(s)
        except ValueError:
            return s[1:-1]
    if not is_key and s.startswith("["):
        if not s.endswith("]"):
            raise ValueError(f"YAML flow 列表未闭合: {s!r}")
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_yaml_parse_scalar(item) for item in _yaml_split_flow(inner)]
    if not is_key and s.startswith("{"):
        if not s.endswith("}"):
            raise ValueError(f"YAML flow 映射未闭合: {s!r}")
        inner = s[1:-1].strip()
        if not inner:
            return {}
        out: dict = {}
        for item in _yaml_split_flow(inner):
            cpos = _yaml_find_colon(item)
            if cpos < 0:
                raise ValueError(f"YAML flow 映射项缺少冒号: {item!r}")
            k = _yaml_parse_scalar(item[:cpos], is_key=True)
            v = _yaml_parse_scalar(item[cpos + 1 :])
            out[k] = v
        return out
    low = s.lower()
    if not is_key:
        if low in ("null", "~"):
            return None
        if low == "true":
            return True
        if low == "false":
            return False
        if re.fullmatch(r"[+-]?(?:0|[1-9][0-9]*)", s):
            return int(s)
        if re.fullmatch(r"[+-]?(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", s):
            return float(s)
    return s


def _parse_yaml_subset(text: str):
    """纯标准库 YAML 子集解析器（PyYAML 不可用时的零依赖回退，覆盖 GitHub Actions 工作流与常见 plan.yaml）。"""
    raw_lines = text.splitlines()
    n = len(raw_lines)
    for lineno, line in enumerate(raw_lines, 1):
        leading = len(line) - len(line.lstrip(" \t"))
        if "\t" in line[:leading]:
            raise ValueError(f"YAML 缩进不允许制表符 (line {lineno})")

    def _is_doc_marker(pos: int, marker: str) -> bool:
        return _yaml_strip_inline_comment(raw_lines[pos]) == marker

    def _next_meaningful(pos: int) -> int:
        while pos < n:
            stripped = raw_lines[pos].strip()
            if not stripped or stripped.startswith("#"):
                pos += 1
                continue
            return pos
        return n

    def _parse_block_scalar(pos: int, parent_indent: int, header: str) -> tuple[str, int]:
        style = header[0]
        rest = header[1:].strip()
        chomp = "clip"
        explicit_ind = 0
        for ch in rest:
            if ch == "-":
                chomp = "strip"
            elif ch == "+":
                chomp = "keep"
            elif ch.isdigit():
                explicit_ind = int(ch)
        collected: list[tuple[int, str]] = []
        while pos < n:
            line = raw_lines[pos]
            if not line.strip():
                collected.append((-1, ""))
                pos += 1
                continue
            ind = len(line) - len(line.lstrip(" "))
            if ind <= parent_indent:
                break
            collected.append((ind, line))
            pos += 1
        non_empty_indents = [ind for ind, _ in collected if ind >= 0]
        if explicit_ind > 0:
            base_ind = parent_indent + explicit_ind
        elif non_empty_indents:
            base_ind = min(non_empty_indents)
        else:
            base_ind = parent_indent + 1
        body_lines = [("" if ind < 0 else line[base_ind:]) for ind, line in collected]
        trailing_blanks = 0
        while body_lines and body_lines[-1] == "":
            body_lines.pop()
            trailing_blanks += 1
        if style == ">":
            folded: list[str] = []
            buf: list[str] = []
            for bl in body_lines:
                if bl == "":
                    if buf:
                        folded.append(" ".join(buf))
                        buf = []
                    folded.append("")
                elif bl.startswith(" "):
                    if buf:
                        folded.append(" ".join(buf))
                        buf = []
                    folded.append(bl)
                else:
                    buf.append(bl)
            if buf:
                folded.append(" ".join(buf))
            content = "\n".join(folded)
        else:
            content = "\n".join(body_lines)
        if not content and trailing_blanks == 0:
            return "", pos
        if chomp == "strip":
            return content, pos
        if chomp == "keep":
            return content + "\n" * (1 + trailing_blanks), pos
        return content + "\n", pos

    def _parse_block(pos: int, min_indent: int):
        pos = _next_meaningful(pos)
        if pos >= n:
            return None, pos
        line = raw_lines[pos]
        indent = len(line) - len(line.lstrip(" "))
        if indent < min_indent:
            return None, pos
        stripped = line[indent:]
        if stripped == "-" or stripped.startswith("- "):
            return _parse_sequence(pos, indent)
        if _yaml_find_colon(_yaml_strip_inline_comment(stripped)) >= 0:
            return _parse_mapping(pos, indent)
        val = _yaml_parse_scalar(_yaml_strip_inline_comment(stripped))
        return val, pos + 1

    def _parse_sequence(pos: int, seq_indent: int) -> tuple[list, int]:
        items: list = []
        while True:
            pos = _next_meaningful(pos)
            if pos >= n:
                break
            line = raw_lines[pos]
            indent = len(line) - len(line.lstrip(" "))
            if indent < seq_indent:
                break
            if indent > seq_indent:
                raise ValueError(f"YAML 列表缩进不一致 (line {pos + 1})")
            stripped = line[indent:]
            if not (stripped == "-" or stripped.startswith("- ")):
                break
            after = stripped[1:]
            if not after.strip():
                pos += 1
                nxt = _next_meaningful(pos)
                if nxt < n and (len(raw_lines[nxt]) - len(raw_lines[nxt].lstrip(" "))) > seq_indent:
                    val, pos = _parse_block(nxt, seq_indent + 1)
                    items.append(val)
                else:
                    items.append(None)
                continue
            ws_len = len(after) - len(after.lstrip(" "))
            item_indent = seq_indent + 1 + ws_len
            item_content = after[ws_len:]
            clean_item = _yaml_strip_inline_comment(item_content)
            cpos = _yaml_find_colon(clean_item)
            if cpos >= 0:
                entry: dict = {}
                key = _yaml_parse_scalar(clean_item[:cpos], is_key=True)
                rest = clean_item[cpos + 1 :].strip()
                pos += 1
                if rest and rest[0] in ("|", ">") and re.fullmatch(r"[|>][0-9+-]*", rest):
                    entry[key], pos = _parse_block_scalar(pos, item_indent, rest)
                elif rest:
                    entry[key] = _yaml_parse_scalar(rest)
                else:
                    nxt = _next_meaningful(pos)
                    if nxt < n:
                        nxt_ind = len(raw_lines[nxt]) - len(raw_lines[nxt].lstrip(" "))
                        nxt_str = raw_lines[nxt][nxt_ind:]
                        if nxt_ind > item_indent or (nxt_ind == item_indent and (nxt_str == "-" or nxt_str.startswith("- "))):
                            entry[key], pos = _parse_block(nxt, nxt_ind)
                        else:
                            entry[key] = None
                    else:
                        entry[key] = None
                nxt = _next_meaningful(pos)
                if nxt < n:
                    nxt_ind = len(raw_lines[nxt]) - len(raw_lines[nxt].lstrip(" "))
                    if nxt_ind == item_indent and not (raw_lines[nxt][nxt_ind:] == "-" or raw_lines[nxt][nxt_ind:].startswith("- ")):
                        extra_map, pos = _parse_mapping(nxt, item_indent)
                        entry.update(extra_map)
                items.append(entry)
            elif clean_item and clean_item[0] in ("|", ">") and re.fullmatch(r"[|>][0-9+-]*", clean_item):
                val, pos = _parse_block_scalar(pos + 1, seq_indent, clean_item)
                items.append(val)
            else:
                items.append(_yaml_parse_scalar(clean_item))
                pos += 1
        return items, pos

    def _parse_mapping(pos: int, map_indent: int) -> tuple[dict, int]:
        mapping: dict = {}
        while True:
            pos = _next_meaningful(pos)
            if pos >= n:
                break
            line = raw_lines[pos]
            indent = len(line) - len(line.lstrip(" "))
            if indent < map_indent:
                break
            if indent > map_indent:
                raise ValueError(f"YAML 映射缩进不一致 (line {pos + 1})")
            stripped = line[indent:]
            if indent == 0 and (_is_doc_marker(pos, "---") or _is_doc_marker(pos, "...")):
                break
            if stripped == "-" or stripped.startswith("- "):
                break
            clean = _yaml_strip_inline_comment(stripped)
            cpos = _yaml_find_colon(clean)
            if cpos < 0:
                raise ValueError(f"YAML 映射行缺少冒号 (line {pos + 1}): {stripped!r}")
            key = _yaml_parse_scalar(clean[:cpos], is_key=True)
            rest = clean[cpos + 1 :].strip()
            pos += 1
            if rest and rest[0] in ("|", ">") and re.fullmatch(r"[|>][0-9+-]*", rest):
                val, pos = _parse_block_scalar(pos, map_indent, rest)
                mapping[key] = val
            elif rest:
                mapping[key] = _yaml_parse_scalar(rest)
            else:
                nxt = _next_meaningful(pos)
                if nxt < n:
                    nxt_ind = len(raw_lines[nxt]) - len(raw_lines[nxt].lstrip(" "))
                    nxt_str = raw_lines[nxt][nxt_ind:]
                    if nxt_ind > map_indent or (nxt_ind == map_indent and (nxt_str == "-" or nxt_str.startswith("- "))):
                        mapping[key], pos = _parse_block(nxt, nxt_ind)
                    else:
                        mapping[key] = None
                else:
                    mapping[key] = None
        return mapping, pos

    start = _next_meaningful(0)
    if start < n and _is_doc_marker(start, "---"):
        start = _next_meaningful(start + 1)
    if start >= n or _is_doc_marker(start, "..."):
        val, pos = None, start
    else:
        val, pos = _parse_block(start, 0)
    tail = _next_meaningful(pos)
    if tail < n and _is_doc_marker(tail, "..."):
        tail = _next_meaningful(tail + 1)
    if tail < n:
        raise ValueError(f"YAML 存在未消费尾部 (line {tail + 1}): {raw_lines[tail]!r}")
    return val


def safe_load_yaml(text: str):
    """优先使用 PyYAML 解析，缺失时自动回退至内置零依赖 YAML 子集解析器。"""
    try:
        import yaml  # 延迟导入，保证零外部硬依赖
    except ImportError:
        return _parse_yaml_subset(text)
    try:
        return yaml.safe_load(text)
    except Exception as exc:
        raise ValueError(f"YAML 解析失败: {exc}") from exc


def _load_yaml_file(path: Path) -> dict:
    data = safe_load_yaml(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"plan YAML 根对象必须为 dict: {path}")
    return data


def load_plan(change_or_file) -> dict:
    """加载变更目录或计划文件（.json / .yaml / .yml），并校验双写一致性。"""
    target = Path(change_or_file)
    if target.is_dir():
        json_path = target / "plan.json"
        yaml_path = target / "plan.yaml"
        if not yaml_path.is_file() and (target / "plan.yml").is_file():
            yaml_path = target / "plan.yml"
        has_json = json_path.is_file()
        has_yaml = yaml_path.is_file()
        if not has_json and not has_yaml:
            raise FileNotFoundError(f"未找到 plan.json 或 plan.yaml: {target}")
        if has_json and has_yaml:
            norm_json = normalize_plan(_load_json_file(json_path))
            norm_yaml = normalize_plan(_load_yaml_file(yaml_path))
            if norm_json != norm_yaml:
                raise ValueError("plan.json 与 plan.yaml 语义不一致")
            return norm_json
        if has_json:
            return normalize_plan(_load_json_file(json_path))
        return normalize_plan(_load_yaml_file(yaml_path))

    if target.is_file():
        suffix = target.suffix.lower()
        if suffix == ".json":
            return normalize_plan(_load_json_file(target))
        if suffix in (".yaml", ".yml"):
            return normalize_plan(_load_yaml_file(target))
        raise ValueError(f"不支持的计划文件后缀: {target}")

    raise FileNotFoundError(f"计划路径不存在: {target}")


def semantic_hash(plan: dict) -> str:
    """对规范化后的锁定契约面计算确定性 UTF-8 SHA-256 hex。"""
    norm = normalize_plan(plan)
    v3 = is_v3_plan(norm)
    domains = []
    for dom in norm.get("domains") or []:
        if not isinstance(dom, dict):
            continue
        leaves = []
        for leaf in dom.get("leaves") or []:
            if not isinstance(leaf, dict):
                continue
            leaf_entry = {
                "id": leaf.get("id"),
                "goal": leaf.get("goal"),
                "symptom_ids": leaf.get("symptom_ids"),
                "depends_on": leaf.get("depends_on", []),
                "touches": leaf.get("touches"),
                "verify": leaf.get("verify"),
                "anchors": leaf.get("anchors"),
            }
            if v3:
                leaf_entry["atomic_reason"] = leaf.get("atomic_reason", "")
                leaf_entry["weight"] = leaf.get("weight")
            leaves.append(leaf_entry)
        domains.append({
            "id": dom.get("id"),
            "milestone": dom.get("milestone"),
            "responsibility": dom.get("responsibility"),
            "depends_on": dom.get("depends_on", []),
            "interface": dom.get("interface"),
            "forbidden": dom.get("forbidden"),
            "capability": dom.get("capability"),
            "leaves": leaves,
        })
    locked = {
        "change": norm.get("change"),
        "why": norm.get("why"),
        "symptom": norm.get("symptom"),
        "adrs": norm.get("adrs"),
        "architecture": norm.get("architecture"),
        "core_logic": norm.get("core_logic"),
        "contracts": norm.get("contracts"),
        "f_gates": norm.get("f_gates"),
        "domains": domains,
    }
    if v3:
        locked["schema_version"] = norm.get("schema_version", 3)
        locked["expected_breaks"] = norm.get("expected_breaks", [])
        locked["allow_test_touches"] = bool(norm.get("allow_test_touches", False))
    for key in ("min_mutation_kill_rate", "critical_ports", "applicable_scenarios"):
        if key in norm:
            locked[key] = norm[key]
    if isinstance(norm.get("design_brief"), dict):
        locked["design_brief"] = norm["design_brief"]
    if isinstance(norm.get("core_suite"), dict):
        locked["core_suite"] = norm["core_suite"]
    if isinstance(norm.get("model_binding"), dict):
        locked["model_binding"] = _locked_model_binding_view(norm["model_binding"])
    encoded = json.dumps(locked, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _sha256_canonical_json(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _strip_key_shallow(obj, key: str):
    if isinstance(obj, dict):
        return {k: copy.deepcopy(v) for k, v in obj.items() if k != key}
    return copy.deepcopy(obj)


def _architectural_contract_payload(norm: dict) -> dict:
    """构建剥离叶切分与叶归属细节后的高层架构契约规范化载荷。"""
    v3 = is_v3_plan(norm)
    payload: dict = {
        "change": copy.deepcopy(norm.get("change")),
        "why": copy.deepcopy(norm.get("why")),
        "symptom": copy.deepcopy(norm.get("symptom")),
        "f_gates": copy.deepcopy(norm.get("f_gates")),
    }
    if v3:
        payload["schema_version"] = norm.get("schema_version", 3)
        payload["expected_breaks"] = copy.deepcopy(norm.get("expected_breaks", []))
        payload["allow_test_touches"] = bool(norm.get("allow_test_touches", False))
    for key in ("min_mutation_kill_rate", "critical_ports", "applicable_scenarios"):
        if key in norm:
            payload[key] = copy.deepcopy(norm[key])
    if isinstance(norm.get("core_suite"), dict):
        payload["core_suite"] = copy.deepcopy(norm["core_suite"])
    if isinstance(norm.get("model_binding"), dict):
        payload["model_binding"] = _locked_model_binding_view(norm["model_binding"])

    adrs = norm.get("adrs")
    if isinstance(adrs, list):
        payload["adrs"] = [_strip_key_shallow(adr, "leaves") for adr in adrs]
    else:
        payload["adrs"] = copy.deepcopy(adrs)

    if isinstance(norm.get("design_brief"), dict):
        brief = copy.deepcopy(norm["design_brief"])
        if isinstance(brief.get("core_algorithms"), list):
            for alg in brief["core_algorithms"]:
                if isinstance(alg, dict):
                    alg.pop("leaves", None)
        payload["design_brief"] = brief

    arch = norm.get("architecture")
    if isinstance(arch, dict):
        modules_out = []
        raw_mods = arch.get("modules")
        if isinstance(raw_mods, list):
            for mod in raw_mods:
                if not isinstance(mod, dict):
                    modules_out.append(copy.deepcopy(mod))
                    continue
                mod_copy = {k: copy.deepcopy(v) for k, v in mod.items() if k not in ("leaves", "ports")}
                raw_ports = mod.get("ports")
                if isinstance(raw_ports, list):
                    mod_copy["ports"] = [_strip_key_shallow(port, "leaves") for port in raw_ports]
                else:
                    mod_copy["ports"] = copy.deepcopy(raw_ports)
                modules_out.append(mod_copy)
        else:
            modules_out = copy.deepcopy(raw_mods)
        payload["architecture"] = {
            "strict_edges": bool(arch.get("strict_edges")) if isinstance(arch.get("strict_edges"), bool) else copy.deepcopy(arch.get("strict_edges")),
            "forbidden_edges": (
                [_strip_key_shallow(fe, "leaves") for fe in arch["forbidden_edges"]]
                if isinstance(arch.get("forbidden_edges"), list)
                else copy.deepcopy(arch.get("forbidden_edges"))
            ),
            "modules": modules_out,
            "edges": (
                [_strip_key_shallow(edge, "leaves") for edge in arch["edges"]]
                if isinstance(arch.get("edges"), list)
                else copy.deepcopy(arch.get("edges"))
            ),
            "state_ownership": (
                [_strip_key_shallow(st, "leaves") for st in arch["state_ownership"]]
                if isinstance(arch.get("state_ownership"), list)
                else copy.deepcopy(arch.get("state_ownership"))
            ),
        }
    else:
        payload["architecture"] = copy.deepcopy(arch)

    core_logic = norm.get("core_logic")
    if isinstance(core_logic, dict):
        seqs = core_logic.get("sequences")
        sms = core_logic.get("state_machines")
        sms_out = []
        if isinstance(sms, list):
            for sm in sms:
                if not isinstance(sm, dict):
                    sms_out.append(copy.deepcopy(sm))
                    continue
                sm_copy = {k: copy.deepcopy(v) for k, v in sm.items() if k not in ("transitions", "leaves")}
                raw_trs = sm.get("transitions")
                if isinstance(raw_trs, list):
                    sm_copy["transitions"] = [_strip_key_shallow(tr, "leaves") for tr in raw_trs]
                else:
                    sm_copy["transitions"] = copy.deepcopy(raw_trs)
                sms_out.append(sm_copy)
        else:
            sms_out = copy.deepcopy(sms)
        payload["core_logic"] = {
            "sequences": (
                [_strip_key_shallow(seq, "leaves") for seq in seqs]
                if isinstance(seqs, list)
                else copy.deepcopy(seqs)
            ),
            "state_machines": sms_out,
        }
    else:
        payload["core_logic"] = copy.deepcopy(core_logic)

    contracts = norm.get("contracts")
    if isinstance(contracts, list):
        payload["contracts"] = [_strip_key_shallow(c, "leaf") for c in contracts]
    else:
        payload["contracts"] = copy.deepcopy(contracts)

    domains = norm.get("domains")
    if isinstance(domains, list):
        doms_out = []
        for dom in domains:
            if not isinstance(dom, dict):
                doms_out.append(copy.deepcopy(dom))
                continue
            doms_out.append({
                "id": copy.deepcopy(dom.get("id")),
                "milestone": copy.deepcopy(dom.get("milestone")),
                "responsibility": copy.deepcopy(dom.get("responsibility")),
                "depends_on": copy.deepcopy(dom.get("depends_on", [])),
                "interface": copy.deepcopy(dom.get("interface")),
                "forbidden": copy.deepcopy(dom.get("forbidden")),
                "capability": copy.deepcopy(dom.get("capability")),
            })
        payload["domains"] = doms_out
    else:
        payload["domains"] = copy.deepcopy(domains)

    return payload


def architectural_hash(plan: dict) -> str:
    """对剥离实施期叶切分与叶归属细节后的高层架构契约计算确定性 SHA-256 hex。"""
    return _sha256_canonical_json(_architectural_contract_payload(normalize_plan(plan)))


def _path_matches_module_prefix(rel_path: str, raw_prefix: str, root_path: Path | None) -> bool:
    if not _is_safe_core_suite_rel_path(rel_path) or not _is_safe_core_suite_rel_path(raw_prefix):
        return False
    norm_rel = _norm_rel_path(rel_path)
    raw_p = str(raw_prefix).strip().replace("\\", "/")
    is_trailing_slash = raw_p.endswith("/")
    norm_p = _norm_rel_path(raw_p)
    if is_trailing_slash:
        is_dir = True
    elif root_path is not None and (root_path / norm_p).is_dir():
        is_dir = True
    elif root_path is not None and (root_path / norm_p).is_file():
        is_dir = False
    else:
        is_dir = PurePosixPath(norm_p).suffix == ""
    if is_dir:
        return norm_rel == norm_p or norm_rel.startswith(norm_p + "/")
    return norm_rel == norm_p


def _index_plan_leaves(norm: dict) -> dict[str, dict]:
    indexed: dict[str, dict] = {}
    for dom in norm.get("domains") or []:
        if not isinstance(dom, dict) or not _is_nonempty_str(dom.get("id")):
            continue
        dom_id = str(dom["id"])
        for leaf in dom.get("leaves") or []:
            if not isinstance(leaf, dict) or not _is_nonempty_str(leaf.get("id")):
                continue
            full_id = f"{dom_id}#{leaf['id']}"
            norm_touches = sorted({
                _norm_rel_path(t)
                for t in (leaf.get("touches") or [])
                if isinstance(t, str) and _norm_rel_path(t)
            })
            indexed[full_id] = {
                "touches": norm_touches,
                "goal": leaf.get("goal"),
                "symptom_ids": copy.deepcopy(leaf.get("symptom_ids")),
                "verify": leaf.get("verify"),
                "anchors": copy.deepcopy(leaf.get("anchors")),
            }
    return indexed


def validate_leaf_amendment(
    locked_plan: dict,
    candidate_plan: dict,
    *,
    repo_root: Path | str | None = None,
    change_dir: Path | str | None = None,
) -> tuple[bool, list[str], dict]:
    """校验模块内叶修订是否不触及高层架构契约且写面严格落在已签活跃模块范围内。"""
    if not isinstance(locked_plan, dict) or not isinstance(candidate_plan, dict):
        err_lines: list[str] = ["FAIL plan:locked_plan 与 candidate_plan 必须为 dict [plan:叶修订参数非法]"]
        return False, err_lines, {"reason": "plan_invalid"}

    repo_str = str(repo_root) if repo_root is not None else None
    cdir_str = str(change_dir) if change_dir is not None else None
    v_rc, v_lines = validate_plan(candidate_plan, repo_root=repo_str, change_dir=cdir_str)
    if v_rc != 0:
        return False, v_lines, {"reason": "plan_invalid"}

    norm_locked = normalize_plan(locked_plan)
    norm_cand = normalize_plan(candidate_plan)
    old_payload = _architectural_contract_payload(norm_locked)
    new_payload = _architectural_contract_payload(norm_cand)
    old_arch_sha = _sha256_canonical_json(old_payload)
    new_arch_sha = _sha256_canonical_json(new_payload)
    if old_arch_sha != new_arch_sha:
        drifted_sections = sorted(
            k
            for k in (set(old_payload.keys()) | set(new_payload.keys()))
            if (k in old_payload) != (k in new_payload) or old_payload.get(k) != new_payload.get(k)
        )
        err_lines = [
            f"FAIL plan:叶修订触及高层架构契约 ({', '.join(drifted_sections)})，禁止免重签放行，请走 Stage-A 重新签核 [plan:架构契约变更]"
        ]
        return False, err_lines, {
            "reason": "architectural_contract_changed",
            "drifted_sections": drifted_sections,
            "locked_architectural_sha256": old_arch_sha,
            "candidate_architectural_sha256": new_arch_sha,
        }

    root_path = _resolve_repo_root(repo_str, cdir_str)
    arch = norm_locked.get("architecture") if isinstance(norm_locked.get("architecture"), dict) else {}
    active_prefixes = [
        str(mod["path_prefix"])
        for mod in (arch.get("modules") or [])
        if isinstance(mod, dict)
        and mod.get("op") in ("add", "modify")
        and _is_nonempty_str(mod.get("path_prefix"))
    ]
    eff_cs = resolve_effective_core_suite(norm_locked, repo_root=root_path)
    allow_test_touches = bool(norm_locked.get("allow_test_touches", False))

    locked_leaves = _index_plan_leaves(norm_locked)
    cand_leaves = _index_plan_leaves(norm_cand)
    original_touches: set[str] = set()
    for info in locked_leaves.values():
        original_touches.update(info["touches"])

    cand_touches: set[str] = set()
    out_of_scope_set: set[str] = set()
    for dom in norm_cand.get("domains") or []:
        if not isinstance(dom, dict):
            continue
        for leaf in dom.get("leaves") or []:
            if not isinstance(leaf, dict):
                continue
            for raw_t in leaf.get("touches") or []:
                if not isinstance(raw_t, str) or not raw_t.strip():
                    continue
                if not _is_safe_core_suite_rel_path(raw_t):
                    out_of_scope_set.add(raw_t.strip())
                    continue
                norm_t = _norm_rel_path(raw_t)
                cand_touches.add(norm_t)
                if norm_t in original_touches:
                    continue
                in_active_mod = any(
                    _path_matches_module_prefix(norm_t, prefix, root_path)
                    for prefix in active_prefixes
                )
                in_allowed_tests = allow_test_touches and norm_t.startswith("tests/")
                in_core_suite = is_core_suite_case_path(norm_t, eff_cs)
                if not (in_active_mod or in_allowed_tests or in_core_suite):
                    out_of_scope_set.add(norm_t)

    if out_of_scope_set:
        out_of_scope = sorted(out_of_scope_set)
        err_lines = [
            f"FAIL plan:叶修订写面越出已签活跃模块范围 ({', '.join(out_of_scope)})，禁止免重签放行，请走 Stage-A 重新签核 [plan:写面越界]"
        ]
        return False, err_lines, {
            "reason": "touches_outside_signed_modules",
            "out_of_scope_touches": out_of_scope,
        }

    affected_leaf_ids = sorted(
        fid
        for fid in (set(locked_leaves.keys()) | set(cand_leaves.keys()))
        if fid not in locked_leaves or fid not in cand_leaves or locked_leaves[fid] != cand_leaves[fid]
    )
    return True, [], {
        "architectural_sha256": new_arch_sha,
        "old_semantic_sha256": semantic_hash(norm_locked),
        "new_semantic_sha256": semantic_hash(norm_cand),
        "new_ack_digest": review_ack_digest(norm_cand),
        "added_touches": sorted(cand_touches - original_touches),
        "removed_touches": sorted(original_touches - cand_touches),
        "affected_leaf_ids": affected_leaf_ids,
    }


_OP_LABELS = {
    "add": "新增",
    "modify": "调整",
    "remove": "移除",
    "keep": "保留",
}
_EQUIV_LABELS = {
    "behavioral_change": "行为有预期变更",
    "observational_equivalent": "外部可观测行为保持等价",
}


def _clean_text(val) -> str:
    if isinstance(val, str):
        stripped = val.strip()
        if stripped and stripped != "-":
            return stripped
    return ""


def _collect_unit_leaves(checkpoints: list[dict]) -> list[str]:
    leaves: list[str] = []
    seen: set[str] = set()
    for cp in checkpoints:
        for lf in cp.get("leaves") or []:
            if _is_nonempty_str(lf) and lf not in seen:
                seen.add(lf)
                leaves.append(lf)
    return leaves if leaves else ["-"]


def _format_leaves_hint(leaves: list[str]) -> str:
    if leaves == ["-"]:
        return "未绑定具体叶任务"
    return f"承载叶范围：{', '.join(leaves)}"


def _extract_expected_break(idx: int, item) -> tuple[str, str, str, list[str]]:
    """从 expected_breaks 条目提取 (break_id, target, reason, leaves)。"""
    if isinstance(item, dict):
        bid = (
            _clean_text(item.get("id"))
            or _clean_text(item.get("target"))
            or _clean_text(item.get("symbol"))
            or _clean_text(item.get("test"))
            or _clean_text(item.get("name"))
            or f"eb-{idx + 1}"
        )
        target = (
            _clean_text(item.get("target"))
            or _clean_text(item.get("symbol"))
            or _clean_text(item.get("test"))
            or _clean_text(item.get("path"))
            or bid
        )
        reason = (
            _clean_text(item.get("reason"))
            or _clean_text(item.get("impact"))
            or _clean_text(item.get("description"))
            or "经审阅允许的预期破坏"
        )
        leaves = list(item.get("leaves") or []) if isinstance(item.get("leaves"), list) else []
        return bid, target, reason, leaves
    text = _clean_text(str(item)) if item is not None else ""
    bid = f"eb-{idx + 1}"
    return bid, text or bid, text or "经审阅允许的预期破坏", []


def derive_review_units(plan: dict) -> list[dict]:
    """按 ADR、架构与状态主权、时序分叉、状态机四类图表认知决策单元确定性导出原位审阅清单。"""
    norm = normalize_plan(plan)
    units: list[dict] = []

    for adr_idx, adr in enumerate(norm.get("adrs") or []):
        if not isinstance(adr, dict):
            continue
        raw_adr_id = adr.get("id", "")
        adr_id = str(raw_adr_id) if _is_nonempty_str(raw_adr_id) else f"adr-{adr_idx}"
        unit_id = f"unit:adr:{adr_id}"
        high_risk = bool(adr.get("high_risk"))
        risk_prefix = "高风险架构决策" if high_risk else "架构决策"
        cp_title = f"{risk_prefix} {raw_adr_id}：{adr.get('title', '')}".strip()
        cp = {
            "id": f"adr:{raw_adr_id}",
            "unit_id": unit_id,
            "category": "adr",
            "high_risk": high_risk,
            "title": cp_title,
            "detail": f"采纳方案：{adr.get('decision', '')}（权衡取舍：{adr.get('tradeoff', '')}）",
            "leaves": list(adr.get("leaves") or []),
        }
        unit_cps = [cp]
        unit_leaves = _collect_unit_leaves(unit_cps)
        rej_count = len([a for a in (adr.get("rejected_alternatives") or []) if isinstance(a, dict)])
        risk_hint = "属高风险全局设计取舍" if high_risk else "属常规设计取舍"
        units.append({
            "unit_id": unit_id,
            "kind": "adr",
            "view_id": "view-review",
            "target_id": f"adr-{adr_id}",
            "title": cp_title,
            "impact_hint": f"{risk_hint}，已对比排除 {rej_count} 项备选路径，{_format_leaves_hint(unit_leaves)}。",
            "high_risk": high_risk,
            "checkpoint_ids": [cp["id"]],
            "checkpoints": unit_cps,
            "leaves": unit_leaves,
        })

    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    arch_unit_id = "unit:architecture:diff"
    arch_cps: list[dict] = []
    n_state = 0
    n_port = 0
    n_breaking = 0
    n_edge = 0

    for st in arch.get("state_ownership") or []:
        if not isinstance(st, dict) or st.get("op") == "keep":
            continue
        n_state += 1
        op_zh = _OP_LABELS.get(str(st.get("op") or ""), str(st.get("op") or "变更"))
        kind = st.get("kind")
        owner = _clean_text(st.get("owner_module")) or "对应模块"
        carrier = _clean_text(st.get("carrier")) or "状态载体"
        if kind == "authority":
            st_title = f"{op_zh}权威真源状态「{st.get('id', '')}」（载体：{carrier}）"
            st_detail = f"由模块 {owner} 独占维护该权威真源状态，不从其他上游状态派生。"
        elif kind == "projection":
            derived = _clean_text(st.get("derived_from")) or "上游权威状态"
            invalidated = _clean_text(st.get("invalidated_by")) or "上游状态变化时"
            rebuilt = _clean_text(st.get("rebuilt_by")) or "按需重算"
            st_title = f"{op_zh}派生投影状态「{st.get('id', '')}」（载体：{carrier}）"
            st_detail = f"由模块 {owner} 承载，自 {derived} 单向派生；当 {invalidated} 时失效，通过 {rebuilt} 重建。"
        else:
            st_title = f"{op_zh}状态归属「{st.get('id', '')}」（载体：{carrier}）"
            st_detail = f"由模块 {owner} 负责维护该状态。"
        arch_cps.append({
            "id": f"state_ownership:{st.get('id', '')}",
            "unit_id": arch_unit_id,
            "category": "state_ownership",
            "title": st_title,
            "detail": st_detail,
            "leaves": list(st.get("leaves") or []),
        })

    for mod in arch.get("modules") or []:
        if not isinstance(mod, dict):
            continue
        for port in mod.get("ports") or []:
            if not isinstance(port, dict):
                continue
            if not port.get("breaking") and port.get("op") == "keep":
                continue
            n_port += 1
            is_breaking = bool(port.get("breaking"))
            if is_breaking:
                n_breaking += 1
            op_zh = _OP_LABELS.get(str(port.get("op") or ""), str(port.get("op") or "变更"))
            port_nature = "破坏性接口端口" if is_breaking else "模块接口端口"
            syms = "、".join(str(s) for s in (port.get("symbols") or []) if _is_nonempty_str(s)) or "无"
            sig = _clean_text(port.get("signature")) or "未声明接口形式"
            arch_cps.append({
                "id": f"breaking_port:{mod.get('id', '')}.{port.get('name', '')}",
                "unit_id": arch_unit_id,
                "category": "breaking_port",
                "breaking": is_breaking,
                "title": f"{op_zh}{port_nature} {mod.get('id', '')}.{port.get('name', '')}",
                "detail": f"公开符号为 {syms}，接口形式：{sig}。",
                "leaves": list(port.get("leaves") or []),
            })

    for edge in arch.get("edges") or []:
        if not isinstance(edge, dict) or edge.get("op") == "keep":
            continue
        n_edge += 1
        op_zh = _OP_LABELS.get(str(edge.get("op") or ""), str(edge.get("op") or "变更"))
        reason = _clean_text(edge.get("reason")) or "调整跨模块调用边界"
        arch_cps.append({
            "id": f"arch_edge:{edge.get('from', '')}->{edge.get('to', '')}:{edge.get('contract', '')}",
            "unit_id": arch_unit_id,
            "category": "arch_edge",
            "title": f"{op_zh}跨模块依赖：{edge.get('from', '')} 调用 {edge.get('to', '')}（经端口 {edge.get('contract', '')}）",
            "detail": f"调用理由与边界说明：{reason}。",
            "leaves": list(edge.get("leaves") or []),
        })

    n_expected_break = 0
    if is_v3_plan(norm):
        expected_breaks = norm.get("expected_breaks")
        if isinstance(expected_breaks, list) and len(expected_breaks) > 0:
            seen_eb_ids: set[str] = set()
            for eb_idx, eb in enumerate(expected_breaks):
                bid, target, reason, eb_leaves = _extract_expected_break(eb_idx, eb)
                if bid in seen_eb_ids:
                    bid = f"{bid}-{eb_idx + 1}"
                seen_eb_ids.add(bid)
                n_expected_break += 1
                arch_cps.append({
                    "id": f"expected_break:{bid}",
                    "unit_id": arch_unit_id,
                    "category": "expected_break",
                    "breaking": True,
                    "title": f"预期破坏确认 {target}",
                    "detail": f"经审阅允许的预期破坏说明：{reason}。",
                    "leaves": eb_leaves,
                })

    if arch_cps:
        arch_high_risk = any(bool(cp.get("breaking")) for cp in arch_cps)
        arch_leaves = _collect_unit_leaves(arch_cps)
        summary_parts = []
        if n_state:
            summary_parts.append(f"{n_state} 项状态主权变更")
        if n_port:
            brk_clause = f"（含 {n_breaking} 项破坏性端口）" if n_breaking else ""
            summary_parts.append(f"{n_port} 项端口契约变更{brk_clause}")
        if n_edge:
            summary_parts.append(f"{n_edge} 条跨模块依赖边调整")
        if n_expected_break:
            summary_parts.append(f"{n_expected_break} 项预期破坏声明")
        risk_clause = (
            "含破坏性接口调整，需核对调用方兼容"
            if arch_high_risk
            else "无破坏性接口签名变更，需核对模块边界与状态派生流向"
        )
        units.append({
            "unit_id": arch_unit_id,
            "kind": "architecture",
            "view_id": "view-architecture",
            "target_id": "arch-svg",
            "title": "架构拓扑、端口契约与状态主权增量图",
            "impact_hint": f"汇总 {'、'.join(summary_parts)}；{risk_clause}，{_format_leaves_hint(arch_leaves)}。",
            "high_risk": arch_high_risk,
            "checkpoint_ids": [cp["id"] for cp in arch_cps],
            "checkpoints": arch_cps,
            "leaves": arch_leaves,
        })

    core_logic = norm.get("core_logic") if isinstance(norm.get("core_logic"), dict) else {}
    for seq_idx, seq in enumerate(core_logic.get("sequences") or []):
        if not isinstance(seq, dict):
            continue
        raw_seq_id = seq.get("id", "")
        seq_id = str(raw_seq_id) if _is_nonempty_str(raw_seq_id) else f"seq-{seq_idx}"
        seq_unit_id = f"unit:sequence:{seq_id}"
        fork = seq.get("fork") if isinstance(seq.get("fork"), dict) else {}
        div_pt = _clean_text(fork.get("divergence_point")) or "关键控制流分叉处"
        g_before = _clean_text(fork.get("guard_before")) or "既有分支"
        g_after = _clean_text(fork.get("guard_after")) or "新分支"
        eq_raw = _clean_text(fork.get("equivalence"))
        eq_clause = f"（{_EQUIV_LABELS.get(eq_raw, eq_raw)}）" if eq_raw else ""
        seq_cp = {
            "id": f"sequence_fork:{raw_seq_id}",
            "unit_id": seq_unit_id,
            "category": "sequence_fork",
            "title": f"时序控制流分叉 {raw_seq_id}：{seq.get('title', '')}".strip(),
            "detail": f"围绕「{div_pt}」，由变更前「{g_before}」切换为变更后「{g_after}」{eq_clause}。",
            "leaves": list(seq.get("leaves") or []),
        }
        seq_cps = [seq_cp]
        seq_leaves = _collect_unit_leaves(seq_cps)
        participants = [str(p) for p in (seq.get("participants") or []) if _is_nonempty_str(p)]
        part_clause = f"跨越 {'、'.join(participants)} 等参与者，" if participants else ""
        units.append({
            "unit_id": seq_unit_id,
            "kind": "sequence",
            "view_id": "view-logic",
            "target_id": f"seq-{seq_id}",
            "title": f"时序分叉图 {seq_id}：{seq.get('title', '')}".strip(),
            "impact_hint": f"{part_clause}在「{div_pt}」处切换执行路径，{_format_leaves_hint(seq_leaves)}。",
            "high_risk": False,
            "checkpoint_ids": [seq_cp["id"]],
            "checkpoints": seq_cps,
            "leaves": seq_leaves,
        })

    for sm_idx, sm in enumerate(core_logic.get("state_machines") or []):
        if not isinstance(sm, dict):
            continue
        raw_sm_id = sm.get("id", "")
        sm_id = str(raw_sm_id) if _is_nonempty_str(raw_sm_id) else f"sm-{sm_idx}"
        sm_unit_id = f"unit:state_machine:{sm_id}"
        sm_cps: list[dict] = []
        for tr in sm.get("transitions") or []:
            if not isinstance(tr, dict) or tr.get("op") == "keep":
                continue
            op_zh = _OP_LABELS.get(str(tr.get("op") or ""), str(tr.get("op") or "变更"))
            fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
            ev = _clean_text(tr.get("event")) or "触发事件"
            disk_state = _clean_text(fp.get("disk")) or "无磁盘副作用"
            mem_state = _clean_text(fp.get("memory")) or "无内存残留"
            retry_policy = _clean_text(fp.get("retry")) or "支持重试恢复"
            sm_cps.append({
                "id": f"state_machine:{raw_sm_id}:{tr.get('id', '')}",
                "unit_id": sm_unit_id,
                "category": "state_machine",
                "title": (
                    f"{op_zh}状态转移 {raw_sm_id}.{tr.get('id', '')}："
                    f"由 {tr.get('from_state', '')} 迁移至 {tr.get('to_state', '')}"
                ),
                "detail": (
                    f"当触发「{ev}」失败或被拦截时："
                    f"磁盘态——{disk_state}；内存态——{mem_state}；重试恢复策略——{retry_policy}。"
                ),
                "leaves": list(tr.get("leaves") or []),
            })
        if sm_cps:
            sm_leaves = _collect_unit_leaves(sm_cps)
            units.append({
                "unit_id": sm_unit_id,
                "kind": "state_machine",
                "view_id": "view-logic",
                "target_id": f"sm-{sm_id}",
                "title": f"状态机异常转移图 {sm_id}：{sm.get('title', '')}".strip(),
                "impact_hint": (
                    f"含 {len(sm_cps)} 条非保留状态转移，属高风险异常三态恢复契约，"
                    f"需核对失败时磁盘态、内存态与重试策略，{_format_leaves_hint(sm_leaves)}。"
                ),
                "high_risk": True,
                "checkpoint_ids": [cp["id"] for cp in sm_cps],
                "checkpoints": sm_cps,
                "leaves": sm_leaves,
            })

    brief = norm.get("design_brief")
    if isinstance(brief, dict):
        bound_diagram_ids: set[str] = set()
        for seq in core_logic.get("sequences") or []:
            if isinstance(seq, dict) and _is_nonempty_str(seq.get("id")):
                bound_diagram_ids.add(str(seq["id"]))
        for sm in core_logic.get("state_machines") or []:
            if isinstance(sm, dict) and _is_nonempty_str(sm.get("id")):
                bound_diagram_ids.add(str(sm["id"]))
        existing_unit_ids = {u["unit_id"] for u in units}
        for alg_idx, alg in enumerate(brief.get("core_algorithms") or []):
            if not isinstance(alg, dict):
                continue
            dref = _clean_text(alg.get("diagram_ref"))
            if dref in bound_diagram_ids and (
                f"unit:sequence:{dref}" in existing_unit_ids
                or f"unit:state_machine:{dref}" in existing_unit_ids
            ):
                continue
            raw_alg_id = alg.get("id", "")
            alg_id = str(raw_alg_id) if _is_nonempty_str(raw_alg_id) else f"alg-{alg_idx}"
            alg_unit_id = f"unit:algorithm:{alg_id}"
            if alg_unit_id in existing_unit_ids:
                continue
            existing_unit_ids.add(alg_unit_id)
            alg_cp_id = f"algorithm:{alg_id}"
            pre = _clean_text(alg.get("preconditions"))
            mechs = [_clean_text(m) for m in (alg.get("core_mechanics") or []) if _clean_text(m)]
            inv = _clean_text(alg.get("invariants"))
            detail_parts = []
            if pre:
                detail_parts.append(f"输入前提：{pre}")
            if mechs:
                detail_parts.append(f"核心机制：{'；'.join(mechs)}")
            if inv:
                detail_parts.append(f"边界与不变量：{inv}")
            alg_cp = {
                "id": alg_cp_id,
                "unit_id": alg_unit_id,
                "category": "algorithm",
                "title": f"核心算法 {alg_id}：{alg.get('title', '')}".strip(),
                "detail": "；".join(detail_parts),
                "leaves": [str(x) for x in (alg.get("leaves") or []) if _is_nonempty_str(x)],
            }
            alg_unit_leaves = _collect_unit_leaves([alg_cp])
            units.append({
                "unit_id": alg_unit_id,
                "kind": "algorithm",
                "view_id": "view-logic",
                "target_id": f"alg-{alg_id}",
                "title": f"核心算法 {alg_id}：{alg.get('title', '')}".strip(),
                "impact_hint": (
                    f"需核对输入前提、{len(mechs)} 步核心机制与正确性不变量，"
                    f"{_format_leaves_hint(alg_unit_leaves)}。"
                ),
                "high_risk": True,
                "checkpoint_ids": [alg_cp_id],
                "checkpoints": [alg_cp],
                "leaves": alg_unit_leaves,
            })

    return units


def derive_review_checkpoints(plan: dict) -> list[dict]:
    """确定性导出面向人类决策的通顺人话审阅焦点清单，每项绑定所属图表决策单元 unit_id。"""
    return [cp for unit in derive_review_units(plan) for cp in unit["checkpoints"]]


def _canonical_ack_checkpoints(plan: dict) -> list[dict]:
    """生成用于 review_ack_digest 的确定性规范结构投影，覆盖全部非 keep 设计增量。"""
    norm = normalize_plan(plan)
    checkpoints: list[dict] = []

    for adr in norm.get("adrs") or []:
        if not isinstance(adr, dict):
            continue
        risk_tag = "高风险 " if adr.get("high_risk") else ""
        checkpoints.append({
            "id": f"adr:{adr.get('id', '')}",
            "category": "adr",
            "high_risk": bool(adr.get("high_risk")),
            "title": f"[{risk_tag}ADR] {adr.get('id', '')}: {adr.get('title', '')}",
            "detail": f"决策: {adr.get('decision', '')} | 权衡: {adr.get('tradeoff', '')}",
            "leaves": list(adr.get("leaves") or []),
        })

    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    for st in arch.get("state_ownership") or []:
        if not isinstance(st, dict) or st.get("op") == "keep":
            continue
        checkpoints.append({
            "id": f"state_ownership:{st.get('id', '')}",
            "category": "state_ownership",
            "title": f"[状态主权 {st.get('op', '')}/{st.get('kind', '')}] {st.get('id', '')} ({st.get('carrier', '')})",
            "detail": (
                f"owner={st.get('owner_module', '')} | derived_from={st.get('derived_from', '')} | "
                f"invalidated_by={st.get('invalidated_by', '')} | rebuilt_by={st.get('rebuilt_by', '')}"
            ),
            "leaves": list(st.get("leaves") or []),
        })

    for mod in arch.get("modules") or []:
        if not isinstance(mod, dict):
            continue
        for port in mod.get("ports") or []:
            if not isinstance(port, dict):
                continue
            if not port.get("breaking") and port.get("op") == "keep":
                continue
            kind_tag = "破坏性端口" if port.get("breaking") else "端口变更"
            checkpoints.append({
                "id": f"breaking_port:{mod.get('id', '')}.{port.get('name', '')}",
                "category": "breaking_port",
                "breaking": bool(port.get("breaking")),
                "title": f"[{kind_tag} {port.get('op', '')}] {mod.get('id', '')}.{port.get('name', '')}",
                "detail": f"signature={port.get('signature', '')} | symbols={','.join(port.get('symbols') or [])}",
                "leaves": list(port.get("leaves") or []),
            })

    for edge in arch.get("edges") or []:
        if not isinstance(edge, dict) or edge.get("op") == "keep":
            continue
        checkpoints.append({
            "id": f"arch_edge:{edge.get('from', '')}->{edge.get('to', '')}:{edge.get('contract', '')}",
            "category": "arch_edge",
            "title": f"[架构边变更 {edge.get('op', '')}] {edge.get('from', '')} -> {edge.get('to', '')} ({edge.get('contract', '')})",
            "detail": edge.get("reason", ""),
            "leaves": list(edge.get("leaves") or []),
        })

    core_logic = norm.get("core_logic") if isinstance(norm.get("core_logic"), dict) else {}
    for seq in core_logic.get("sequences") or []:
        if not isinstance(seq, dict):
            continue
        fork = seq.get("fork") if isinstance(seq.get("fork"), dict) else {}
        checkpoints.append({
            "id": f"sequence_fork:{seq.get('id', '')}",
            "category": "sequence_fork",
            "title": f"[时序分叉] {seq.get('id', '')}: {seq.get('title', '')}",
            "detail": (
                f"分叉点: {fork.get('divergence_point', '')} | "
                f"before: {fork.get('guard_before', '')} -> after: {fork.get('guard_after', '')}"
            ),
            "leaves": list(seq.get("leaves") or []),
        })

    for sm in core_logic.get("state_machines") or []:
        if not isinstance(sm, dict):
            continue
        for tr in sm.get("transitions") or []:
            if not isinstance(tr, dict) or tr.get("op") == "keep":
                continue
            fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
            checkpoints.append({
                "id": f"state_machine:{sm.get('id', '')}:{tr.get('id', '')}",
                "category": "state_machine",
                "title": f"[状态转移 {tr.get('op', '')}] {sm.get('id', '')}.{tr.get('id', '')}: {tr.get('from_state', '')} -> {tr.get('to_state', '')}",
                "detail": (
                    f"event={tr.get('event', '')} | "
                    f"failure_post(disk={fp.get('disk', '')}; memory={fp.get('memory', '')}; retry={fp.get('retry', '')})"
                ),
                "leaves": list(tr.get("leaves") or []),
            })

    if is_v3_plan(norm):
        expected_breaks = norm.get("expected_breaks")
        if isinstance(expected_breaks, list) and len(expected_breaks) > 0:
            seen_eb_ids: set[str] = set()
            for eb_idx, eb in enumerate(expected_breaks):
                bid, target, reason, eb_leaves = _extract_expected_break(eb_idx, eb)
                if bid in seen_eb_ids:
                    bid = f"{bid}-{eb_idx + 1}"
                seen_eb_ids.add(bid)
                checkpoints.append({
                    "id": f"expected_break:{bid}",
                    "category": "expected_break",
                    "breaking": True,
                    "title": f"[预期破坏] {target}",
                    "detail": reason,
                    "leaves": eb_leaves,
                })

    brief = norm.get("design_brief")
    if isinstance(brief, dict):
        bg = brief.get("background_and_goals") if isinstance(brief.get("background_and_goals"), dict) else {}
        ca = brief.get("conceptual_architecture") if isinstance(brief.get("conceptual_architecture"), dict) else {}
        checkpoints.append({
            "id": "design_brief:overview",
            "category": "design_brief",
            "title": "[高层简报] 背景目标与概念架构",
            "detail": json.dumps(
                {"background_and_goals": bg, "conceptual_architecture": ca},
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            "leaves": [],
        })
        for alg in brief.get("core_algorithms") or []:
            if not isinstance(alg, dict):
                continue
            checkpoints.append({
                "id": f"design_brief:algorithm:{alg.get('id', '')}",
                "category": "design_brief_algorithm",
                "title": f"[核心算法] {alg.get('id', '')}: {alg.get('title', '')}",
                "detail": json.dumps(
                    {
                        "diagram_ref": alg.get("diagram_ref", ""),
                        "preconditions": alg.get("preconditions", ""),
                        "core_mechanics": list(alg.get("core_mechanics") or []),
                        "invariants": alg.get("invariants", ""),
                    },
                    sort_keys=True,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                "leaves": list(alg.get("leaves") or []),
            })
        for tr in brief.get("tradeoffs") or []:
            if not isinstance(tr, dict):
                continue
            checkpoints.append({
                "id": f"design_brief:tradeoff:{tr.get('adr_id', '')}",
                "category": "design_brief_tradeoff",
                "title": f"[方案取舍] {tr.get('adr_id', '')}: {tr.get('topic', '')}",
                "detail": json.dumps(
                    {
                        "chosen": tr.get("chosen", ""),
                        "rejected": tr.get("rejected", ""),
                        "impact": tr.get("impact", ""),
                    },
                    sort_keys=True,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                "leaves": [],
            })

    return checkpoints


def review_ack_digest(plan: dict) -> str:
    """基于语义哈希与规范化审阅焦点投影计算确定性 64 位小写 hex 确认摘要。"""
    payload = {
        "semantic_sha256": semantic_hash(plan),
        "checkpoints": _canonical_ack_checkpoints(plan),
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def leaf_graph(plan: dict) -> dict[str, set[str]]:
    """展开域级与叶级 depends_on，返回 {full_leaf_id: set_of_prereq_full_leaf_ids}。"""
    domains = plan.get("domains") if isinstance(plan, dict) else None
    if not isinstance(domains, list):
        return {}

    domain_leaves: dict[str, list[str]] = {}
    for dom in domains:
        if not isinstance(dom, dict) or not _is_nonempty_str(dom.get("id")):
            continue
        dom_id = dom["id"]
        leaves = dom.get("leaves")
        if not isinstance(leaves, list):
            domain_leaves[dom_id] = []
            continue
        domain_leaves[dom_id] = [
            f"{dom_id}#{lf['id']}"
            for lf in leaves
            if isinstance(lf, dict) and _is_nonempty_str(lf.get("id"))
        ]

    graph: dict[str, set[str]] = {}
    for dom in domains:
        if not isinstance(dom, dict) or not _is_nonempty_str(dom.get("id")):
            continue
        dom_id = dom["id"]
        dom_prereqs: set[str] = set()
        d_deps = dom.get("depends_on")
        if isinstance(d_deps, list):
            for dep in d_deps:
                if not _is_nonempty_str(dep):
                    continue
                if "#" in dep:
                    dom_prereqs.add(dep)
                elif dep in domain_leaves:
                    dom_prereqs.update(domain_leaves[dep])

        leaves = dom.get("leaves")
        if not isinstance(leaves, list):
            continue
        for lf in leaves:
            if not isinstance(lf, dict) or not _is_nonempty_str(lf.get("id")):
                continue
            full_id = f"{dom_id}#{lf['id']}"
            prereqs = set(dom_prereqs)
            l_deps = lf.get("depends_on")
            if isinstance(l_deps, list):
                for dep in l_deps:
                    if not _is_nonempty_str(dep):
                        continue
                    prereqs.add(dep if "#" in dep else f"{dom_id}#{dep}")
            graph[full_id] = prereqs
    return graph


def _resolve_repo_root(repo_root, change_dir) -> Path | None:
    if repo_root is not None:
        return Path(repo_root)
    if change_dir is None:
        return None
    cur = Path(change_dir).resolve()
    for parent in (cur, *cur.parents):
        if parent.name == "openspec" and parent.parent != parent:
            return parent.parent
    return None


def _command_test_files(command: str, root: Path) -> list[Path]:
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in tokens:
        if not raw or raw.startswith("-"):
            continue
        base = raw.split("::", 1)[0]
        if base.endswith(".py"):
            cand = root / base
            if cand.is_file() and cand not in seen:
                seen.add(cand)
                found.append(cand)
        elif "." in base and "/" not in base and "=" not in base:
            parts = base.split(".")
            for idx in range(len(parts), 0, -1):
                cand = root / ("/".join(parts[:idx]) + ".py")
                if cand.is_file():
                    if cand not in seen:
                        seen.add(cand)
                        found.append(cand)
                    break
    return found


def _file_uses_mock(path: Path) -> bool:
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        return _MOCK_REGEX.search(source) is not None

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in ("mock", "unittest.mock") or alias.name.startswith(("mock.", "unittest.mock.")):
                    return True
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod in ("mock", "unittest.mock") or mod.startswith(("mock.", "unittest.mock.")):
                return True
            if mod == "unittest" and any(a.name == "mock" for a in node.names):
                return True
            if any(a.name in _MOCK_IDENT_NAMES for a in node.names):
                return True
        elif isinstance(node, ast.Name) and node.id in _MOCK_IDENT_NAMES:
            return True
        elif isinstance(node, ast.Attribute) and node.attr in _MOCK_ATTR_NAMES:
            return True
        elif isinstance(node, ast.arg) and node.arg == "monkeypatch":
            return True
    return False


def _is_test_consumer_path(path_part: str) -> bool:
    norm = path_part.strip().replace("\\", "/")
    if norm.startswith("./"):
        norm = norm[2:]
    if norm.startswith("tests/") or "/tests/" in norm:
        return True
    fname = PurePosixPath(norm).name
    if fname.startswith("test_") and fname.endswith(".py"):
        return True
    return fname.endswith(_TEST_FILE_EXTS)


def _is_test_touch_path(path_part: str) -> bool:
    """判断写面路径是否指向测试目录或测试文件。"""
    if _is_test_consumer_path(path_part):
        return True
    norm = path_part.strip().replace("\\", "/")
    if norm.startswith("./"):
        norm = norm[2:]
    if not norm:
        return False
    p = PurePosixPath(norm)
    if any(seg in ("tests", "__tests__") for seg in p.parts):
        return True
    fname = p.name
    if fname.startswith("test_"):
        return True
    return fname.endswith(_TEST_TOUCH_EXTS)


def _find_cycle(graph: dict[str, set[str]]) -> list[str] | None:
    color = {node: 0 for node in graph}
    stack: list[str] = []

    def dfs(node: str) -> list[str] | None:
        color[node] = 1
        stack.append(node)
        for dep in sorted(graph[node]):
            if dep not in graph:
                continue
            if color[dep] == 1:
                return stack[stack.index(dep):] + [dep]
            if color[dep] == 0:
                cy = dfs(dep)
                if cy is not None:
                    return cy
        stack.pop()
        color[node] = 2
        return None

    for node in sorted(graph):
        if color[node] == 0:
            cy = dfs(node)
            if cy is not None:
                return cy
    return None


def _check_deprecated_v1(plan: dict, lines: list[str]) -> int:
    deprecated = []
    if "dataflow" in plan:
        deprecated.append("dataflow")
    arch = plan.get("architecture")
    if isinstance(arch, dict) and "allow_edges" in arch:
        deprecated.append("architecture.allow_edges")
    if deprecated:
        return fail(lines, f"plan:检测到已废弃的 v1 字段: {', '.join(deprecated)} (✗R43)", "plan:废弃字段残留")
    return 0


def _check_top_level(plan, lines: list[str]) -> int:
    if not isinstance(plan, dict):
        missing = ["root(非字典)"]
    else:
        missing = []
        for key in _TOP_STR_KEYS:
            if not _is_nonempty_str(plan.get(key)):
                missing.append(key)
        for key in _TOP_DICT_KEYS:
            val = plan.get(key)
            if not isinstance(val, dict) or not val:
                missing.append(key)
        if not isinstance(plan.get("core_logic"), dict):
            missing.append("core_logic")
        for key in _TOP_LIST_KEYS:
            val = plan.get(key)
            if not isinstance(val, list) or len(val) == 0:
                missing.append(key)
    if missing:
        return fail(lines, f"plan:顶层必填段缺失或为空: {', '.join(missing)}", "plan:顶层缺段")
    return 0


def _check_adrs_and_architecture(adrs, arch, lines: list[str]) -> int:
    errs: list[str] = []

    if isinstance(adrs, list):
        seen_adr_ids: set[str] = set()
        for idx, adr in enumerate(adrs):
            if not isinstance(adr, dict):
                errs.append(f"adrs[{idx}] 非字典")
                continue
            aid = adr.get("id")
            if not _is_nonempty_str(aid):
                errs.append(f"adrs[{idx}].id 为空")
            elif aid in seen_adr_ids:
                errs.append(f"ADR id 重复: {aid}")
            else:
                seen_adr_ids.add(aid)
            label = aid or f"adrs[{idx}]"
            for req in ("title", "decision", "tradeoff"):
                if not _is_nonempty_str(adr.get(req)):
                    errs.append(f"{label}.{req} 为空")
            if not isinstance(adr.get("high_risk"), bool):
                errs.append(f"{label}.high_risk 非 bool")
            rejs = adr.get("rejected_alternatives")
            if not isinstance(rejs, list) or len(rejs) == 0:
                errs.append(f"{label}.rejected_alternatives 为空")
            else:
                for r_idx, alt in enumerate(rejs):
                    if (
                        not isinstance(alt, dict)
                        or not _is_nonempty_str(alt.get("option"))
                        or not _is_nonempty_str(alt.get("reason"))
                    ):
                        errs.append(f"{label}.rejected_alternatives[{r_idx}] 缺 option/reason")

    if isinstance(arch, dict) and arch:
        if not isinstance(arch.get("strict_edges"), bool):
            errs.append("architecture.strict_edges 非 bool")

        modules = arch.get("modules")
        module_ids: set[str] = set()
        if not isinstance(modules, list) or len(modules) == 0:
            errs.append("architecture.modules 为空")
        else:
            for idx, mod in enumerate(modules):
                if not isinstance(mod, dict):
                    errs.append(f"modules[{idx}] 非字典")
                    continue
                mid = mod.get("id")
                if not _is_nonempty_str(mid):
                    errs.append(f"modules[{idx}].id 为空")
                elif mid in module_ids:
                    errs.append(f"模块 id 重复: {mid}")
                else:
                    module_ids.add(mid)
                mlabel = mid or f"modules[{idx}]"
                for req in ("path_prefix", "role"):
                    if not _is_nonempty_str(mod.get(req)):
                        errs.append(f"{mlabel}.{req} 为空")
                _check_short_label(mod, "label", mlabel, errs)
                mop = mod.get("op")
                if mop not in _VALID_OPS:
                    errs.append(f"{mlabel}.op 非法({mop})")
                ports = mod.get("ports")
                if not isinstance(ports, list) or (mop != "remove" and len(ports) == 0):
                    errs.append(f"{mlabel}.ports 缺失或为空")
                elif isinstance(ports, list):
                    for p_idx, port in enumerate(ports):
                        if not isinstance(port, dict):
                            errs.append(f"{mlabel}.ports[{p_idx}] 非字典")
                            continue
                        pname = port.get("name")
                        plabel = f"{mlabel}.{pname or f'ports[{p_idx}]'}"
                        if not _is_nonempty_str(pname) or not _is_nonempty_str(port.get("signature")):
                            errs.append(f"{plabel} 缺 name/signature")
                        if not _is_nonempty_str_list(port.get("symbols")):
                            errs.append(f"{plabel}.symbols 非空字符串列表校验失败")
                        if port.get("op") not in _VALID_OPS:
                            errs.append(f"{plabel}.op 非法({port.get('op')})")
                        if not isinstance(port.get("breaking"), bool):
                            errs.append(f"{plabel}.breaking 非 bool")

        active_edge_pairs: set[tuple[str, str]] = set()
        edges = arch.get("edges")
        if not isinstance(edges, list):
            errs.append("architecture.edges 非列表")
        else:
            for idx, edge in enumerate(edges):
                if not isinstance(edge, dict):
                    errs.append(f"edges[{idx}] 非字典")
                    continue
                src, dst = edge.get("from"), edge.get("to")
                eop = edge.get("op")
                if not _is_nonempty_str(src) or not _is_nonempty_str(dst):
                    errs.append(f"edges[{idx}] 缺 from/to")
                elif module_ids and (src not in module_ids or dst not in module_ids):
                    errs.append(f"edges[{idx}] 引用未声明模块 {src}->{dst}")
                elif src == dst:
                    errs.append(f"edges[{idx}] 存在自环 {src}->{dst}")
                if not _is_nonempty_str(edge.get("contract")) or not _is_nonempty_str(edge.get("reason")):
                    errs.append(f"edges[{idx}] 缺 contract/reason")
                if eop not in _VALID_OPS:
                    errs.append(f"edges[{idx}].op 非法({eop})")
                elif _is_nonempty_str(src) and _is_nonempty_str(dst) and eop != "remove":
                    active_edge_pairs.add((src, dst))

        f_edges = arch.get("forbidden_edges")
        if not isinstance(f_edges, list):
            errs.append("architecture.forbidden_edges 非列表")
        else:
            for idx, fe in enumerate(f_edges):
                if not isinstance(fe, dict):
                    errs.append(f"forbidden_edges[{idx}] 非字典")
                    continue
                src, dst = fe.get("from"), fe.get("to")
                if not _is_nonempty_str(src) or not _is_nonempty_str(dst):
                    errs.append(f"forbidden_edges[{idx}] 缺 from/to")
                elif module_ids and (src not in module_ids or dst not in module_ids):
                    errs.append(f"forbidden_edges[{idx}] 引用未声明模块 {src}->{dst}")
                if not _is_nonempty_str(fe.get("reason")):
                    errs.append(f"forbidden_edges[{idx}].reason 为空")
                if (src, dst) in active_edge_pairs:
                    errs.append(f"forbidden_edges[{idx}] 与活跃边冲突 {src}->{dst}")

        ownership = arch.get("state_ownership")
        if not isinstance(ownership, list) or len(ownership) == 0:
            errs.append("architecture.state_ownership 为空")
        else:
            seen_state_ids: set[str] = set()
            for idx, st in enumerate(ownership):
                if not isinstance(st, dict):
                    errs.append(f"state_ownership[{idx}] 非字典")
                    continue
                sid = st.get("id")
                if not _is_nonempty_str(sid):
                    errs.append(f"state_ownership[{idx}].id 为空")
                elif sid in seen_state_ids:
                    errs.append(f"state_ownership id 重复: {sid}")
                else:
                    seen_state_ids.add(sid)
                slabel = sid or f"state_ownership[{idx}]"
                kind = st.get("kind")
                if kind not in _VALID_OWNERSHIP_KINDS:
                    errs.append(f"{slabel}.kind 非法({kind})")
                if not _is_nonempty_str(st.get("carrier")):
                    errs.append(f"{slabel}.carrier 为空")
                owner = st.get("owner_module")
                if not _is_nonempty_str(owner) or (module_ids and owner not in module_ids):
                    errs.append(f"{slabel}.owner_module 非已声明模块({owner})")
                if st.get("op") not in _VALID_OPS:
                    errs.append(f"{slabel}.op 非法({st.get('op')})")
                for field in ("derived_from", "invalidated_by", "rebuilt_by"):
                    val = st.get(field)
                    if not _is_nonempty_str(val):
                        errs.append(f"{slabel}.{field} 为空")
                    elif kind == "projection" and val.strip() == "-":
                        errs.append(f"{slabel} projection.{field} 为 '-'")

    if errs:
        return fail(lines, f"plan:架构增量非法: {'; '.join(errs)} (✗R43)", "plan:架构增量非法")
    return 0


def _check_flow_steps(steps, label: str, require_nonempty: bool, errs: list[str]) -> None:
    if not isinstance(steps, list):
        errs.append(f"{label} 非列表")
        return
    if require_nonempty and len(steps) == 0:
        errs.append(f"{label} 为空")
        return
    for idx, step in enumerate(steps):
        if (
            not isinstance(step, dict)
            or not _is_nonempty_str(step.get("from"))
            or not _is_nonempty_str(step.get("to"))
            or not _is_nonempty_str(step.get("action"))
        ):
            errs.append(f"{label}[{idx}] 缺 from/to/action")
        else:
            _check_short_label(step, "label", f"{label}[{idx}]", errs)


NODE_LABEL_MAX_WIDTH = 8


def _check_short_label(obj: dict, key: str, ptr: str, errs: list[str], max_width: int = NODE_LABEL_MAX_WIDTH) -> None:
    if key not in obj:
        return
    val = obj.get(key)
    if not _is_nonempty_str(val):
        errs.append(f"{ptr}.{key} 须为非空字符串")
    elif display_width(val.strip().rstrip("？?")) > max_width:
        errs.append(f"{ptr}.{key} 显示宽度超过 {max_width} 个中文字宽（英文按半宽计）: {val}")


def _check_core_logic(core_logic, lines: list[str]) -> int:
    if not isinstance(core_logic, dict):
        return fail(lines, "plan:核心逻辑建模缺失: core_logic 非字典 (✗R43)", "plan:核心逻辑建模缺失")

    errs: list[str] = []
    seqs = core_logic.get("sequences")
    sms = core_logic.get("state_machines")
    if not isinstance(seqs, list):
        errs.append("core_logic.sequences 非列表")
        seqs = []
    if not isinstance(sms, list):
        errs.append("core_logic.state_machines 非列表")
        sms = []
    if not errs and len(seqs) == 0 and len(sms) == 0:
        errs.append("sequences 与 state_machines 均为空")

    seen_seq_ids: set[str] = set()
    for idx, seq in enumerate(seqs):
        if not isinstance(seq, dict):
            errs.append(f"sequences[{idx}] 非字典")
            continue
        qid = seq.get("id")
        if not _is_nonempty_str(qid):
            errs.append(f"sequences[{idx}].id 为空")
        elif qid in seen_seq_ids:
            errs.append(f"sequence id 重复: {qid}")
        else:
            seen_seq_ids.add(qid)
        qlabel = qid or f"sequences[{idx}]"
        if not _is_nonempty_str(seq.get("title")):
            errs.append(f"{qlabel}.title 为空")
        if not _is_nonempty_str_list(seq.get("participants")):
            errs.append(f"{qlabel}.participants 为空")
        _check_flow_steps(seq.get("shared_prefix"), f"{qlabel}.shared_prefix", False, errs)
        _check_flow_steps(seq.get("shared_suffix"), f"{qlabel}.shared_suffix", False, errs)
        fork = seq.get("fork")
        if not isinstance(fork, dict):
            errs.append(f"{qlabel}.fork 缺失")
        else:
            for key in ("divergence_point", "guard_before", "guard_after", "equivalence"):
                if not _is_nonempty_str(fork.get(key)):
                    errs.append(f"{qlabel}.fork.{key} 为空")
            _check_short_label(fork, "divergence_label", f"{qlabel}.fork", errs, NODE_LABEL_MAX_WIDTH - 1)
            _check_short_label(fork, "merge_label", f"{qlabel}.fork", errs)
            _check_flow_steps(fork.get("branch_before"), f"{qlabel}.fork.branch_before", True, errs)
            _check_flow_steps(fork.get("branch_after"), f"{qlabel}.fork.branch_after", True, errs)

    seen_sm_ids: set[str] = set()
    for idx, sm in enumerate(sms):
        if not isinstance(sm, dict):
            errs.append(f"state_machines[{idx}] 非字典")
            continue
        smid = sm.get("id")
        if not _is_nonempty_str(smid):
            errs.append(f"state_machines[{idx}].id 为空")
        elif smid in seen_sm_ids:
            errs.append(f"state_machine id 重复: {smid}")
        else:
            seen_sm_ids.add(smid)
        slabel = smid or f"state_machines[{idx}]"
        if not _is_nonempty_str(sm.get("title")):
            errs.append(f"{slabel}.title 为空")
        states = sm.get("states")
        if not _is_nonempty_str_list(states):
            errs.append(f"{slabel}.states 为空")
            state_set: set[str] = set()
        else:
            state_set = {s.strip() for s in states}
        if not _is_nonempty_str_list(sm.get("invariants")):
            errs.append(f"{slabel}.invariants 为空")
        trs = sm.get("transitions")
        if not isinstance(trs, list) or len(trs) == 0:
            errs.append(f"{slabel}.transitions 为空")
        else:
            seen_tr_ids: set[str] = set()
            for t_idx, tr in enumerate(trs):
                if not isinstance(tr, dict):
                    errs.append(f"{slabel}.transitions[{t_idx}] 非字典")
                    continue
                tid = tr.get("id")
                if not _is_nonempty_str(tid):
                    errs.append(f"{slabel}.transitions[{t_idx}].id 为空")
                elif tid in seen_tr_ids:
                    errs.append(f"{slabel} transition id 重复: {tid}")
                else:
                    seen_tr_ids.add(tid)
                tlabel = f"{slabel}.{tid or f'transitions[{t_idx}]'}"
                for sfield in ("from_state", "to_state"):
                    sval = tr.get(sfield)
                    if not _is_nonempty_str(sval) or (state_set and sval.strip() not in state_set):
                        errs.append(f"{tlabel}.{sfield} 非已声明状态({sval})")
                for tfield in ("event", "guard", "action"):
                    if not _is_nonempty_str(tr.get(tfield)):
                        errs.append(f"{tlabel}.{tfield} 为空")
                if tr.get("op") not in _VALID_OPS:
                    errs.append(f"{tlabel}.op 非法({tr.get('op')})")
                fp = tr.get("failure_post")
                if not isinstance(fp, dict):
                    errs.append(f"{tlabel}.failure_post 缺失")
                else:
                    for fp_key in ("disk", "memory", "retry"):
                        fp_val = fp.get(fp_key)
                        if not _is_nonempty_str(fp_val) or fp_val.strip() == "-":
                            errs.append(f"{tlabel}.failure_post.{fp_key} 无效")

    if errs:
        return fail(lines, f"plan:核心逻辑建模缺失: {'; '.join(errs)} (✗R43)", "plan:核心逻辑建模缺失")
    return 0


def _check_delta_leaf_mapping(plan: dict, all_leaf_ids: set[str], lines: list[str]) -> int:
    missing: list[str] = []

    def check_leaves(label: str, item, require_nonempty: bool) -> None:
        if not isinstance(item, dict):
            return
        leaves = item.get("leaves")
        if not isinstance(leaves, list):
            missing.append(f"{label} 缺 leaves 列表")
            return
        if require_nonempty and len(leaves) == 0:
            missing.append(f"{label} 非 keep 增量缺少承载叶")
            return
        for lid in leaves:
            if not _is_nonempty_str(lid) or (all_leaf_ids and lid not in all_leaf_ids):
                missing.append(f"{label} 引用未知叶 {lid}")

    for idx, adr in enumerate(plan.get("adrs") or []):
        aid = adr.get("id") if isinstance(adr, dict) else None
        check_leaves(f"adrs[{aid or idx}]", adr, True)

    arch = plan.get("architecture")
    if isinstance(arch, dict):
        for idx, mod in enumerate(arch.get("modules") or []):
            if not isinstance(mod, dict):
                continue
            mid = mod.get("id") or str(idx)
            check_leaves(f"module:{mid}", mod, mod.get("op") != "keep")
            for p_idx, port in enumerate(mod.get("ports") or []):
                if not isinstance(port, dict):
                    continue
                pname = port.get("name") or str(p_idx)
                check_leaves(f"port:{mid}.{pname}", port, port.get("op") != "keep")
        for idx, edge in enumerate(arch.get("edges") or []):
            if not isinstance(edge, dict):
                continue
            elabel = f"edge:{edge.get('from', '?')}->{edge.get('to', '?')}[{idx}]"
            check_leaves(elabel, edge, edge.get("op") != "keep")
        for idx, st in enumerate(arch.get("state_ownership") or []):
            if not isinstance(st, dict):
                continue
            slabel = f"state:{st.get('id') or idx}"
            check_leaves(slabel, st, st.get("op") != "keep")

    cl = plan.get("core_logic")
    if isinstance(cl, dict):
        for idx, seq in enumerate(cl.get("sequences") or []):
            if not isinstance(seq, dict):
                continue
            check_leaves(f"sequence:{seq.get('id') or idx}", seq, True)
        for idx, sm in enumerate(cl.get("state_machines") or []):
            if not isinstance(sm, dict):
                continue
            smid = sm.get("id") or str(idx)
            for t_idx, tr in enumerate(sm.get("transitions") or []):
                if not isinstance(tr, dict):
                    continue
                tid = tr.get("id") or str(t_idx)
                check_leaves(f"transition:{smid}.{tid}", tr, tr.get("op") != "keep")

    cs = plan.get("core_suite")
    if isinstance(cs, dict) and cs.get("op", "add") != "keep":
        check_leaves("core_suite", cs, True)

    if missing:
        return fail(lines, f"plan:增量缺叶映射: {'; '.join(missing)} (✗R43)", "plan:增量缺叶映射")
    return 0


def _check_symptom(symptom: dict, root: Path | None, lines: list[str], is_v3: bool = False) -> tuple[int, set[str]]:
    bad = 0
    declared_symptoms: set[str] = set()
    sym_errs: list[str] = []

    quotes = symptom.get("user_quotes")
    if not isinstance(quotes, list) or len(quotes) == 0:
        sym_errs.append("user_quotes 为空")
    else:
        for idx, item in enumerate(quotes):
            if not isinstance(item, dict) or not _is_nonempty_str(item.get("id")) or not _is_nonempty_str(item.get("quote")):
                sym_errs.append(f"user_quotes[{idx}] 缺 id/quote")
            else:
                declared_symptoms.add(item["id"].strip())

    anchor_test = symptom.get("anchor_test")
    cmd = ""
    if is_v3:
        if anchor_test is not None:
            if not isinstance(anchor_test, dict):
                sym_errs.append("anchor_test 非字典")
            elif _is_nonempty_str(anchor_test.get("command")):
                cmd = anchor_test["command"]
    else:
        if not isinstance(anchor_test, dict):
            sym_errs.append("anchor_test 缺失")
        else:
            if not _is_nonempty_str(anchor_test.get("command")):
                sym_errs.append("anchor_test.command 为空")
            else:
                cmd = anchor_test["command"]
            if not _is_nonempty_str_list(anchor_test.get("test_cases")):
                sym_errs.append("anchor_test.test_cases 为空")
            if not _is_nonempty_str(anchor_test.get("red_log")):
                sym_errs.append("anchor_test.red_log 为空")

    must_no = symptom.get("must_answer_no")
    must_no_ok = (
        isinstance(must_no, dict)
        and isinstance(must_no.get("answer"), str)
        and must_no["answer"].strip().startswith("不会")
    )
    if is_v3 and must_no is False:
        must_no_ok = True
    if not must_no_ok:
        sym_errs.append("must_answer_no.answer 未以「不会」开头")

    if sym_errs:
        bad += fail(lines, f"plan:症状或必答一问未满足: {'; '.join(sym_errs)}", "plan:必答一问未否定")

    if cmd and root is not None:
        mocked = []
        for tfile in _command_test_files(cmd, root):
            if _file_uses_mock(tfile):
                try:
                    rel = tfile.relative_to(root).as_posix()
                except ValueError:
                    rel = str(tfile)
                mocked.append(rel)
        if mocked:
            bad += fail(lines, f"plan:症状锚测试含 mock {mocked[0]}:1 (✗R14)", "plan:症状锚含mock")

    return bad, declared_symptoms


def _check_domains_and_leaves(
    domains: list,
    declared_symptoms: set[str],
    lines: list[str],
    is_v3: bool = False,
    root: Path | None = None,
    allow_test_touches: bool = False,
    effective_core_suite: dict | None = None,
) -> tuple[int, set[str], set[str]]:
    bad = 0
    all_domain_ids: set[str] = set()
    all_leaf_ids: set[str] = set()
    missing_fields: list[str] = []
    orphan_leaves: list[str] = []
    anchor_mismatches: list[str] = []
    bad_consumer_fmt: list[str] = []
    test_consumers: list[tuple[str, str]] = []

    for d_idx, dom in enumerate(domains):
        if not isinstance(dom, dict) or not _is_nonempty_str(dom.get("id")):
            missing_fields.append(f"domains[{d_idx}].id")
            continue
        dom_id = dom["id"]
        if dom_id in all_domain_ids:
            missing_fields.append(f"重复域 {dom_id}")
        all_domain_ids.add(dom_id)
        leaves = dom.get("leaves")
        if not isinstance(leaves, list) or len(leaves) == 0:
            missing_fields.append(f"{dom_id}.leaves")
            continue

        for l_idx, leaf in enumerate(leaves):
            if not isinstance(leaf, dict):
                missing_fields.append(f"{dom_id}.leaves[{l_idx}]")
                continue
            lid = leaf.get("id")
            full_id = f"{dom_id}#{lid}" if _is_nonempty_str(lid) else f"{dom_id}#[{l_idx}]"
            if _is_nonempty_str(lid):
                if full_id in all_leaf_ids:
                    missing_fields.append(f"重复叶 {full_id}")
                all_leaf_ids.add(full_id)

            anchors = leaf.get("anchors")
            verify = leaf.get("verify")
            touches = leaf.get("touches")
            if is_v3:
                if (
                    not _is_nonempty_str(lid)
                    or not _is_nonempty_str(leaf.get("goal"))
                    or not _is_nonempty_str_list(touches)
                    or (anchors is not None and not isinstance(anchors, dict))
                ):
                    missing_fields.append(full_id)
                if "weight" in leaf and leaf["weight"] is not None:
                    w = leaf["weight"]
                    if isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or w <= 0:
                        missing_fields.append(f"{full_id}.weight")
            else:
                if (
                    not _is_nonempty_str(lid)
                    or not _is_nonempty_str(leaf.get("goal"))
                    or not _is_nonempty_str_list(touches)
                    or not _is_nonempty_str(verify)
                    or not isinstance(anchors, dict)
                ):
                    missing_fields.append(full_id)

            sids = leaf.get("symptom_ids")
            if not _is_nonempty_str_list(sids) or (declared_symptoms and any(s.strip() not in declared_symptoms for s in sids)):
                orphan_leaves.append(full_id)

            check_anchors = isinstance(anchors, dict) and (
                not is_v3
                or bool(anchors.get("pos"))
                or bool(anchors.get("neg"))
                or _is_nonempty_str(anchors.get("consumer"))
            )
            if check_anchors:
                pos = anchors.get("pos")
                neg = anchors.get("neg")
                if not _is_nonempty_str_list(pos) or not _is_nonempty_str_list(neg):
                    anchor_mismatches.append(full_id)
                elif _is_nonempty_str(verify) and any(a not in verify for a in (*pos, *neg)):
                    anchor_mismatches.append(full_id)

                consumer = anchors.get("consumer")
                if not isinstance(consumer, str) or "#" not in consumer:
                    bad_consumer_fmt.append(full_id)
                else:
                    cpath, csym = consumer.split("#", 1)
                    if not cpath.strip() or not csym.strip():
                        bad_consumer_fmt.append(full_id)
                    elif _is_test_consumer_path(cpath):
                        test_consumers.append((full_id, consumer))

            if is_v3 and isinstance(touches, list):
                unique_touches: set[str] = set()
                for t in touches:
                    if not isinstance(t, str):
                        continue
                    ts = t.strip()
                    if not ts:
                        continue
                    norm_t = ts.replace("\\", "/")
                    if norm_t.startswith("./"):
                        norm_t = norm_t[2:]
                    unique_touches.add(norm_t)
                    if ts.endswith("/") or ts in (".", "./") or (root is not None and (root / ts).is_dir()):
                        bad += fail(
                            lines,
                            f"plan:叶 {full_id} touches 禁止目录前缀 {t}，须按具体单文件分叶 (✗R44)",
                            "plan:写面禁止目录前缀",
                        )
                    if (
                        not allow_test_touches
                        and _is_test_touch_path(t)
                        and not is_core_suite_case_path(t, effective_core_suite)
                    ):
                        bad += fail(
                            lines,
                            f"plan:叶 {full_id} touches 含测试文件 {t}，v3 即焚验证须置于仓外 Sandbox_ephemeral/harness/ (✗R45)",
                            "plan:生产树禁驻留测试",
                        )
                if len(unique_touches) > 1 and not _is_nonempty_str(leaf.get("atomic_reason")):
                    bad += fail(
                        lines,
                        f"plan:叶 {full_id} 含 {len(touches)} 个文件却未按文件分叶且缺 atomic_reason (✗R44)",
                        "plan:单叶多文件未声明",
                    )

    if missing_fields:
        bad += fail(lines, f"plan:叶字段缺失 {', '.join(missing_fields)}", "plan:叶字段缺失")
    if orphan_leaves:
        bad += fail(lines, f"plan:叶 {orphan_leaves[0]} 无有效症状溯源 (✗R34)", "plan:叶缺症状溯源")
    if anchor_mismatches:
        bad += fail(lines, f"plan:叶 {anchor_mismatches[0]} 正负锚与验证命令不一致 (✗R29)", "plan:三锚不一致")
    if bad_consumer_fmt:
        bad += fail(lines, f"plan:叶 {bad_consumer_fmt[0]} 消费者锚需满足 <路径>#<记号>", "plan:消费者锚格式")
    if test_consumers:
        fid, cval = test_consumers[0]
        bad += fail(lines, f"plan:叶 {fid} 消费者锚指向测试文件 {cval} (✗R14)", "plan:消费者锚指向测试")

    return bad, all_domain_ids, all_leaf_ids


def _check_contracts(contracts: list, all_leaf_ids: set[str], lines: list[str]) -> int:
    seen_ids: set[str] = set()
    errs: list[str] = []
    for idx, c in enumerate(contracts):
        if not isinstance(c, dict):
            errs.append(f"contracts[{idx}] 非字典")
            continue
        cid = c.get("id")
        if not _is_nonempty_str(cid):
            errs.append(f"contracts[{idx}].id 为空")
        elif cid in seen_ids:
            errs.append(f"契约 id 重复: {cid}")
        else:
            seen_ids.add(cid)

        kind = c.get("kind")
        if kind not in ("MUST", "MUST-NOT"):
            errs.append(f"{cid or idx}: kind 非法({kind})")

        witness = c["witness"] if "witness" in c else "test"
        if witness not in ("test", "detector", "unjudged"):
            errs.append(f"{cid or idx}: witness 非法({witness})")

        leaf_ref = c["leaf"] if "leaf" in c else "-"
        if not _is_nonempty_str(leaf_ref):
            errs.append(f"{cid or idx}: leaf 为空")
        elif leaf_ref != "-" and all_leaf_ids and leaf_ref not in all_leaf_ids:
            errs.append(f"{cid or idx}: leaf 不存在({leaf_ref})")

    if errs:
        return fail(lines, f"plan:契约字段非法: {'; '.join(errs)}", "plan:契约字段非法")
    return 0


def _check_dependencies(
    plan: dict,
    domains: list,
    all_domain_ids: set[str],
    all_leaf_ids: set[str],
    lines: list[str],
    is_v3: bool = False,
) -> int:
    bad = 0
    missing_deps: list[str] = []
    for dom in domains:
        if not isinstance(dom, dict) or not _is_nonempty_str(dom.get("id")):
            continue
        dom_id = dom["id"]
        d_deps = dom.get("depends_on", [])
        if not isinstance(d_deps, list):
            missing_deps.append(f"{dom_id}.depends_on 非列表")
        else:
            if is_v3 and len(d_deps) > 0:
                bad += fail(
                    lines,
                    f"plan:域 {dom_id} 禁止声明域级粗粒度 depends_on ({d_deps})，须按叶在 leaf.depends_on 编排 (✗R44)",
                    "plan:禁止整域粗依赖",
                )
            for dep in d_deps:
                if not _is_nonempty_str(dep):
                    missing_deps.append(f"{dom_id} 存在空依赖")
                elif "#" in dep and dep not in all_leaf_ids:
                    missing_deps.append(f"{dom_id} -> {dep}")
                elif "#" not in dep and dep not in all_domain_ids:
                    missing_deps.append(f"{dom_id} -> {dep}")

        leaves = dom.get("leaves")
        if not isinstance(leaves, list):
            continue
        for lf in leaves:
            if not isinstance(lf, dict) or not _is_nonempty_str(lf.get("id")):
                continue
            full_id = f"{dom_id}#{lf['id']}"
            l_deps = lf.get("depends_on", [])
            if not isinstance(l_deps, list):
                missing_deps.append(f"{full_id}.depends_on 非列表")
            else:
                for dep in l_deps:
                    if not _is_nonempty_str(dep):
                        missing_deps.append(f"{full_id} 存在空依赖")
                        continue
                    target = dep if "#" in dep else f"{dom_id}#{dep}"
                    if target not in all_leaf_ids:
                        missing_deps.append(f"{full_id} -> {dep}")

    if missing_deps:
        bad += fail(lines, f"plan:依赖目标缺失: {', '.join(missing_deps)}", "plan:依赖目标缺失")

    cycle = _find_cycle(leaf_graph(plan))
    if cycle is not None:
        cycle_str = " -> ".join(cycle)
        bad += fail(lines, f"plan:依赖图成环 {cycle_str} (✗R02)", "plan:依赖成环")
    return bad


def _check_brief_coding_noise(node, path: str, lines: list[str]) -> int:
    bad = 0
    if isinstance(node, dict):
        for key, val in node.items():
            if key in _BRIEF_SKIP_KEYS:
                continue
            bad += _check_brief_coding_noise(val, f"{path}.{key}", lines)
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            bad += _check_brief_coding_noise(item, f"{path}[{idx}]", lines)
    elif isinstance(node, str):
        for label, pattern in _BRIEF_NOISE_PATTERNS:
            matched_hit = ""
            for match in pattern.finditer(node):
                hit = match.group(0).strip()
                if label == "源码文件路径" and _is_allowed_tech_proper_noun(hit):
                    continue
                matched_hit = hit
                break
            if matched_hit:
                bad += fail(
                    lines,
                    f"plan:高层简报 {path} 混入编码噪音（{label}: {matched_hit}）",
                    "plan:高层混入编码噪音",
                )
                break
    return bad


def _check_mechanical_title(value, path: str, lines: list[str]) -> int:
    if not _is_nonempty_str(value):
        return 0
    cleaned = value.strip()
    if _MECHANICAL_TITLE_RE.match(cleaned):
        return fail(
            lines,
            f"plan:高层简报 {path} 禁止使用机械序号标题（{cleaned}）",
            "plan:高层简报失格",
        )
    return 0


def _check_design_brief(
    brief,
    all_leaf_ids: set[str],
    lines: list[str],
    architecture=None,
    core_logic=None,
    adrs=None,
) -> int:
    bad = 0
    if not isinstance(brief, dict) or len(brief) == 0:
        return fail(lines, "plan:design_brief 必须为非空对象", "plan:高层简报失格")

    valid_module_ids: set[str] = set()
    if isinstance(architecture, dict):
        for mod in architecture.get("modules") or []:
            if isinstance(mod, dict) and _is_nonempty_str(mod.get("id")):
                valid_module_ids.add(str(mod["id"]))

    valid_diagram_refs: set[str] = set()
    if isinstance(core_logic, dict):
        for seq in core_logic.get("sequences") or []:
            if isinstance(seq, dict) and _is_nonempty_str(seq.get("id")):
                valid_diagram_refs.add(str(seq["id"]))
        for sm in core_logic.get("state_machines") or []:
            if isinstance(sm, dict) and _is_nonempty_str(sm.get("id")):
                valid_diagram_refs.add(str(sm["id"]))

    valid_adr_ids: set[str] = set()
    if isinstance(adrs, list):
        for adr in adrs:
            if isinstance(adr, dict) and _is_nonempty_str(adr.get("id")):
                valid_adr_ids.add(str(adr["id"]))

    bg = brief.get("background_and_goals")
    if not isinstance(bg, dict):
        bad += fail(lines, "plan:design_brief 缺少 background_and_goals 对象", "plan:高层简报失格")
    else:
        for key, limit in (("pain_point", 180), ("goal", 180), ("scope_boundary", 220)):
            val = bg.get(key)
            if not _is_nonempty_str(val):
                bad += fail(
                    lines,
                    f"plan:design_brief.background_and_goals.{key} 必须为非空字符串",
                    "plan:高层简报失格",
                )
            elif len(val.strip()) > limit:
                bad += fail(
                    lines,
                    f"plan:design_brief.background_and_goals.{key} 字数 {len(val.strip())} 超过上限 {limit}",
                    "plan:高层简报失格",
                )

    ca = brief.get("conceptual_architecture")
    if not isinstance(ca, dict):
        bad += fail(lines, "plan:design_brief 缺少 conceptual_architecture 对象", "plan:高层简报失格")
    else:
        overview = ca.get("overview")
        if not _is_nonempty_str(overview):
            bad += fail(
                lines,
                "plan:design_brief.conceptual_architecture.overview 必须为非空字符串",
                "plan:高层简报失格",
            )
        elif len(overview.strip()) > 220:
            bad += fail(
                lines,
                f"plan:design_brief.conceptual_architecture.overview 字数 {len(overview.strip())} 超过上限 220",
                "plan:高层简报失格",
            )

        comps = ca.get("components")
        if not isinstance(comps, list) or len(comps) == 0:
            bad += fail(
                lines,
                "plan:design_brief.conceptual_architecture.components 必须为非空列表",
                "plan:高层简报失格",
            )
        else:
            for idx, comp in enumerate(comps):
                prefix = f"plan:design_brief.conceptual_architecture.components[{idx}]"
                if not isinstance(comp, dict):
                    bad += fail(lines, f"{prefix} 必须为对象", "plan:高层简报失格")
                    continue
                comp_id = comp.get("id")
                if not _is_nonempty_str(comp_id):
                    bad += fail(lines, f"{prefix}.id 必须为非空字符串", "plan:高层简报失格")
                elif valid_module_ids and str(comp_id) not in valid_module_ids:
                    bad += fail(
                        lines,
                        f"{prefix}.id={comp_id!r} 未在 architecture.modules 中声明（悬空组件外键）",
                        "plan:高层简报失格",
                    )
                for key, limit in (("name", 28), ("responsibility", 140)):
                    val = comp.get(key)
                    if not _is_nonempty_str(val):
                        bad += fail(lines, f"{prefix}.{key} 必须为非空字符串", "plan:高层简报失格")
                    elif len(val.strip()) > limit:
                        bad += fail(
                            lines,
                            f"{prefix}.{key} 字数 {len(val.strip())} 超过上限 {limit}",
                            "plan:高层简报失格",
                        )
                bad += _check_mechanical_title(comp.get("name"), f"{prefix}.name", lines)
                chg = comp.get("change")
                if chg is not None and chg != "" and chg not in _VALID_OPS:
                    bad += fail(
                        lines,
                        f"{prefix}.change={chg!r} 非法，须属于 {sorted(_VALID_OPS)}",
                        "plan:高层简报失格",
                    )

        walk = ca.get("walkthrough")
        if not isinstance(walk, list) or not (2 <= len(walk) <= 5):
            walk_len = len(walk) if isinstance(walk, list) else -1
            bad += fail(
                lines,
                f"plan:design_brief.conceptual_architecture.walkthrough 步数 {walk_len} 不在 2..5 范围",
                "plan:高层简报失格",
            )
        else:
            for idx, step in enumerate(walk):
                prefix = f"plan:design_brief.conceptual_architecture.walkthrough[{idx}]"
                if not isinstance(step, dict):
                    bad += fail(lines, f"{prefix} 必须为对象", "plan:高层简报失格")
                    continue
                for key, limit in (("title", 40), ("explanation", 200)):
                    val = step.get(key)
                    if not _is_nonempty_str(val):
                        bad += fail(lines, f"{prefix}.{key} 必须为非空字符串", "plan:高层简报失格")
                    elif len(val.strip()) > limit:
                        bad += fail(
                            lines,
                            f"{prefix}.{key} 字数 {len(val.strip())} 超过上限 {limit}",
                            "plan:高层简报失格",
                        )
                bad += _check_mechanical_title(step.get("title"), f"{prefix}.title", lines)

    algs = brief.get("core_algorithms")
    if not isinstance(algs, list) or len(algs) == 0:
        bad += fail(
            lines,
            "plan:design_brief.core_algorithms 必须为非空列表",
            "plan:核心算法披露缺失",
        )
    else:
        for idx, alg in enumerate(algs):
            prefix = f"plan:design_brief.core_algorithms[{idx}]"
            if not isinstance(alg, dict):
                bad += fail(lines, f"{prefix} 必须为对象", "plan:核心算法披露缺失")
                continue
            for key in ("id", "title", "preconditions", "invariants"):
                if not _is_nonempty_str(alg.get(key)):
                    bad += fail(
                        lines,
                        f"{prefix}.{key} 缺失或为空",
                        "plan:核心算法披露缺失",
                    )
            for key, limit in (("title", 60), ("preconditions", 220), ("invariants", 240)):
                val = alg.get(key)
                if _is_nonempty_str(val) and len(val.strip()) > limit:
                    bad += fail(
                        lines,
                        f"{prefix}.{key} 字数 {len(val.strip())} 超过上限 {limit}",
                        "plan:高层简报失格",
                    )
            bad += _check_mechanical_title(alg.get("title"), f"{prefix}.title", lines)
            dref = alg.get("diagram_ref")
            if dref is not None and str(dref).strip() != "":
                dref_s = str(dref).strip()
                if dref_s not in valid_diagram_refs:
                    bad += fail(
                        lines,
                        f"{prefix}.diagram_ref={dref_s!r} 未在 core_logic.sequences/state_machines 中声明（悬空图引用）",
                        "plan:高层简报失格",
                    )
            mechs = alg.get("core_mechanics")
            if not isinstance(mechs, list) or not (1 <= len(mechs) <= 4):
                mech_len = len(mechs) if isinstance(mechs, list) else -1
                bad += fail(
                    lines,
                    f"{prefix}.core_mechanics 步数 {mech_len} 不在 1..4 范围",
                    "plan:核心算法披露缺失",
                )
            else:
                for m_idx, m_val in enumerate(mechs):
                    if not _is_nonempty_str(m_val):
                        bad += fail(
                            lines,
                            f"{prefix}.core_mechanics[{m_idx}] 必须为非空字符串",
                            "plan:核心算法披露缺失",
                        )
                    elif len(m_val.strip()) > 220:
                        bad += fail(
                            lines,
                            f"{prefix}.core_mechanics[{m_idx}] 字数 {len(m_val.strip())} 超过上限 220",
                            "plan:高层简报失格",
                        )
            alg_leaves = alg.get("leaves")
            if not _is_nonempty_str_list(alg_leaves):
                bad += fail(
                    lines,
                    f"{prefix}.leaves 必须为非空字符串列表",
                    "plan:核心算法披露缺失",
                )
            elif all_leaf_ids:
                unknown_leaves = [lf for lf in alg_leaves if lf not in all_leaf_ids]
                if unknown_leaves:
                    bad += fail(
                        lines,
                        f"{prefix}.leaves 引用未声明叶号 {unknown_leaves}",
                        "plan:核心算法披露缺失",
                    )

    if "tradeoffs" in brief and brief.get("tradeoffs") is not None:
        tradeoffs = brief.get("tradeoffs")
        if not isinstance(tradeoffs, list) or len(tradeoffs) == 0:
            bad += fail(
                lines,
                "plan:design_brief.tradeoffs 必须为非空列表",
                "plan:高层简报失格",
            )
        else:
            for idx, item in enumerate(tradeoffs):
                prefix = f"plan:design_brief.tradeoffs[{idx}]"
                if not isinstance(item, dict):
                    bad += fail(lines, f"{prefix} 必须为对象", "plan:高层简报失格")
                    continue
                for key in ("adr_id", "topic", "chosen", "rejected", "impact"):
                    val = item.get(key)
                    if not _is_nonempty_str(val):
                        bad += fail(lines, f"{prefix}.{key} 必须为非空字符串", "plan:高层简报失格")
                    elif len(val.strip()) > 240:
                        bad += fail(
                            lines,
                            f"{prefix}.{key} 字数 {len(val.strip())} 超过上限 240",
                            "plan:高层简报失格",
                        )
                adr_ref = item.get("adr_id")
                if _is_nonempty_str(adr_ref) and valid_adr_ids and str(adr_ref).strip() not in valid_adr_ids:
                    bad += fail(
                        lines,
                        f"{prefix}.adr_id={adr_ref!r} 未在 adrs 中声明（悬空决策外键）",
                        "plan:高层简报失格",
                    )
                bad += _check_mechanical_title(item.get("topic"), f"{prefix}.topic", lines)

    bad += _check_brief_coding_noise(brief, "design_brief", lines)
    return bad


def _norm_str_list(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [item.strip() for item in raw if isinstance(item, str) and item.strip()]


def _norm_core_suite_paths(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        norm = _norm_rel_path(item)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def _parse_kill_rate(val) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    fval = float(val)
    if not math.isfinite(fval) or not (0.0 < fval <= 1.0):
        return None
    return fval


def _is_safe_core_suite_rel_path(val) -> bool:
    if not _is_nonempty_str(val):
        return False
    raw = val.strip().replace("\\", "/")
    if raw.startswith("/") or PurePosixPath(raw).is_absolute():
        return False
    norm = _norm_rel_path(raw)
    if not norm or norm == ".":
        return False
    parts = PurePosixPath(norm).parts
    if ".." in parts or ":" in parts[0]:
        return False
    return True


def _is_noop_core_suite_command(cmd: str) -> bool:
    stripped = cmd.strip()
    if not stripped or stripped in ("true", ":", "echo"):
        return True
    if stripped.startswith("echo ") and "&&" not in stripped and ";" not in stripped:
        return True
    return False


def _load_base_core_suite(repo_root) -> dict | None:
    if repo_root is None:
        return None
    topo_path = Path(repo_root) / "openspec" / "topology.json"
    if not topo_path.is_file():
        return None
    try:
        topo = json.loads(topo_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(topo, dict):
        return None
    base_cs = topo.get("core_suite")
    return base_cs if isinstance(base_cs, dict) else None


def resolve_effective_core_suite(plan: dict, repo_root=None) -> dict | None:
    """结合 plan.core_suite 与可选 openspec/topology.json 基线推导有效常驻核心套件。"""
    base_cs = _load_base_core_suite(repo_root)
    cs = plan.get("core_suite") if isinstance(plan, dict) else None
    if cs is not None and not isinstance(cs, dict):
        return None

    policy = {}
    for key, default in (("min_mutation_kill_rate", 0.8), ("critical_ports", []),
                         ("applicable_scenarios", []), ("product_budgets", [])):
        for source in (cs, plan, base_cs):
            if isinstance(source, dict) and key in source and source[key] is not None:
                policy[key] = copy.deepcopy(source[key])
                break
        else:
            policy[key] = default
    policy["critical_ports"] = _norm_str_list(policy["critical_ports"])
    policy["applicable_scenarios"] = _norm_str_list(policy["applicable_scenarios"])

    if isinstance(cs, dict):
        raw_op = cs.get("op")
        op = str(raw_op).strip() if _is_nonempty_str(raw_op) else ("modify" if base_cs else "add")
        if op == "remove":
            return None
        inherit_base = op == "keep" and base_cs is not None
        runner_cmd = str(cs.get("runner_command") or "").strip() if isinstance(cs.get("runner_command"), str) else ""
        if not runner_cmd and inherit_base and isinstance(base_cs.get("runner_command"), str):
            runner_cmd = base_cs["runner_command"].strip()
        case_paths = _norm_core_suite_paths(cs.get("case_paths"))
        if not case_paths and inherit_base:
            case_paths = _norm_core_suite_paths(base_cs.get("case_paths"))
        ci_manifests = _norm_core_suite_paths(cs.get("ci_manifests"))
        if not ci_manifests and inherit_base:
            ci_manifests = _norm_core_suite_paths(base_cs.get("ci_manifests"))
        ci_match_tokens = _norm_str_list(cs.get("ci_match_tokens"))
        if not ci_match_tokens and inherit_base:
            ci_match_tokens = _norm_str_list(base_cs.get("ci_match_tokens"))
        waive_reason = (
            cs.get("waive_orphan_golden_reason").strip()
            if isinstance(cs.get("waive_orphan_golden_reason"), str)
            else ""
        )
        return {
            "op": op,
            "runner_command": runner_cmd,
            "case_paths": case_paths,
            "ci_manifests": ci_manifests,
            "ci_match_tokens": ci_match_tokens,
            **policy,
            "leaves": _norm_str_list(cs.get("leaves")),
            "waive_orphan_golden_reason": waive_reason,
        }

    if base_cs is not None:
        base_runner = base_cs.get("runner_command").strip() if isinstance(base_cs.get("runner_command"), str) else ""
        if base_runner:
            waive_reason = (
                base_cs.get("waive_orphan_golden_reason").strip()
                if isinstance(base_cs.get("waive_orphan_golden_reason"), str)
                else ""
            )
            return {
                "op": "keep",
                "runner_command": base_runner,
                "case_paths": _norm_core_suite_paths(base_cs.get("case_paths")),
                "ci_manifests": _norm_core_suite_paths(base_cs.get("ci_manifests")),
                "ci_match_tokens": _norm_str_list(base_cs.get("ci_match_tokens")),
                **policy,
                "leaves": _norm_str_list(base_cs.get("leaves")),
                "waive_orphan_golden_reason": waive_reason,
            }
    return None


def is_core_suite_case_path(rel_path: str, core_suite: dict | None) -> bool:
    """判断相对路径是否命中 core_suite.case_paths 受控目录前缀或精确文件。"""
    if not isinstance(core_suite, dict) or core_suite.get("op") == "remove":
        return False
    if not _is_safe_core_suite_rel_path(rel_path):
        return False
    norm_rel = _norm_rel_path(rel_path)
    raw_paths = core_suite.get("case_paths")
    if not isinstance(raw_paths, list):
        return False
    for cp in raw_paths:
        if not _is_safe_core_suite_rel_path(cp):
            continue
        norm_cp = _norm_rel_path(cp)
        if norm_rel == norm_cp or norm_rel.startswith(norm_cp + "/"):
            return True
    return False


def _direct_ci_command(command: str) -> list[str]:
    if not isinstance(command, str) or re.search(r"[;&|`<>\n\r$]", command):
        return []
    try:
        argv = shlex.split(command, comments=True)
    except ValueError:
        return []
    if not argv or Path(argv[0]).name in ("echo", "printf", "true", ":", "exit", "false"):
        return []
    return argv


def verify_core_suite_ci_wiring(core_suite: dict | None, repo_root) -> tuple[bool, str]:
    """核验仓库（或父 Git 仓顶层）声明的 CI 清单是否真实调用核心套件执行锚点。"""
    if not isinstance(core_suite, dict) or core_suite.get("op") == "remove":
        return True, ""
    runner_cmd = str(core_suite.get("runner_command") or "").strip()
    ci_manifests = _norm_str_list(core_suite.get("ci_manifests"))
    match_tokens = _norm_str_list(core_suite.get("ci_match_tokens"))
    if not runner_cmd or not ci_manifests:
        return False, "core_suite 缺少非空 runner_command 或 ci_manifests"
    if repo_root is None:
        return False, "缺少仓库根目录，无法核验 CI 清单"

    root_path = Path(repo_root).resolve()
    git_top_loaded = False
    git_top: Path | None = None
    error = _policy_error(core_suite)
    if error:
        return False, error
    budgets = core_suite.get("product_budgets", [])
    for budget in budgets:
        if _norm_rel_path(budget["ci_manifest"]) not in _norm_core_suite_paths(ci_manifests):
            return False, f"预算 CI 入口未登记: {budget['ci_manifest']}"
    effective_texts: list[str] = []

    for manifest_rel in ci_manifests:
        if not _is_safe_core_suite_rel_path(manifest_rel):
            return False, f"CI 清单路径非法或越界: {manifest_rel}"
        norm_manifest = _norm_rel_path(manifest_rel)
        found_file: Path | None = None
        cand = (root_path / norm_manifest).resolve()
        try:
            cand.relative_to(root_path)
            if cand.is_file():
                found_file = cand
        except ValueError:
            pass
        if found_file is None:
            if not git_top_loaded:
                git_top_loaded = True
                ok_top, out_top = _git_output(root_path, ["rev-parse", "--show-toplevel"])
                if ok_top and out_top.strip():
                    git_top = Path(out_top.strip()).resolve()
            if git_top is not None:
                top_cand = (git_top / norm_manifest).resolve()
                try:
                    top_cand.relative_to(git_top)
                    if top_cand.is_file():
                        found_file = top_cand
                except ValueError:
                    pass
        if found_file is None:
            return False, f"CI 清单文件不存在: {norm_manifest}"
        try:
            raw_text = found_file.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return False, f"CI 清单文件不可读: {norm_manifest} ({exc})"
        required = [b for b in budgets if _norm_rel_path(b["ci_manifest"]) == norm_manifest]
        if required:
            try:
                workflow = safe_load_yaml(raw_text)
            except ValueError as exc:
                return False, f"CI 清单解析失败: {exc}"
            jobs = workflow.get("jobs") if isinstance(workflow, dict) else None
            commands = []
            for job in jobs.values() if isinstance(jobs, dict) else ():
                if not isinstance(job, dict) or "if" in job or job.get("continue-on-error"):
                    continue
                steps = job.get("steps")
                for step in steps if isinstance(steps, list) else ():
                    if not isinstance(step, dict) or "if" in step or step.get("continue-on-error"):
                        continue
                    argv = _direct_ci_command(step.get("run", "").strip() if isinstance(step.get("run"), str) else "")
                    if argv:
                        commands.append(argv)
            for budget in required:
                if _direct_ci_command(budget["measurement_command"]) not in commands:
                    return False, f"CI 清单 {norm_manifest} 缺少直接测量步骤: {budget['metric']}"
            effective_texts.extend(" ".join(cmd) for cmd in commands)
        else:
            for line in raw_text.splitlines():
                command = re.sub(r"^\s*(?:-\s*)?(?:run:\s*)?", "", line)
                argv = _direct_ci_command(command)
                if argv:
                    effective_texts.append(" ".join(argv))

    expected_tokens = match_tokens if match_tokens else [runner_cmd]
    missing_tokens = [
        tok for tok in expected_tokens
        if not any(tok in txt for txt in effective_texts)
    ]
    if missing_tokens:
        return False, f"CI 清单 ({', '.join(ci_manifests)}) 未包含核心套件执行锚点 {expected_tokens}"
    return True, ""


def _policy_error(policy: dict) -> str:
    rate = policy.get("min_mutation_kill_rate")
    if rate is not None and _parse_kill_rate(rate) is None:
        return f"min_mutation_kill_rate={rate!r} 须为 (0, 1] 数值"
    for key in ("critical_ports", "applicable_scenarios"):
        ids = policy.get(key, [])
        if not isinstance(ids, list) or any(not _is_nonempty_str(x) or x != x.strip() for x in ids) or len(ids) != len(set(ids)):
            return f"{key} 须为无重复的非空字符串 ID 列表"
    budgets = policy.get("product_budgets", [])
    if not isinstance(budgets, list):
        return "product_budgets 须为列表"
    for index, budget in enumerate(budgets):
        label = f"product_budgets[{index}]"
        if not isinstance(budget, dict):
            return f"{label} 须为对象"
        for key in ("source", "metric", "unit", "measurement_command"):
            if not _is_nonempty_str(budget.get(key)):
                return f"{label}.{key} 缺失或为空"
        for key in ("ci_manifest", "artifact_path"):
            if not _is_safe_core_suite_rel_path(budget.get(key)):
                return f"{label}.{key} 须为仓库内相对路径"
        if budget.get("operator") not in ("<", "<=", ">", ">="):
            return f"{label}.operator 非法"
        limit = budget.get("threshold")
        if type(limit) not in (int, float) or (isinstance(limit, float) and not math.isfinite(limit)):
            return f"{label}.threshold 须为有限数值"
        if not _direct_ci_command(budget["measurement_command"]):
            return f"{label}.measurement_command 须为直接执行的测量命令"
        if "build_command" in budget and budget.get("build_command") is not None:
            bcmd = budget.get("build_command")
            if not _is_nonempty_str(bcmd) or "\n" in bcmd or "\r" in bcmd:
                return f"{label}.build_command 须为非空单行构建命令"
            if re.search(r"(?:\bSKIP_BUILD\b|\bUSE_STALE_BUILD\b|\bUSE_CACHED_BUILD\b|--skip-build\b|--no-build\b)", bcmd, re.IGNORECASE):
                return f"{label}.build_command 禁止包含跳过构建标记"
    return ""


def _check_core_suite_contract(plan: dict, lines: list[str]) -> int:
    if "product_budgets" in plan:
        return fail(lines, "plan:product_budgets 请在 core_suite 中声明", "plan:核心套件契约非法")
    error = _policy_error(plan)
    if error:
        return fail(lines, f"plan:{error}", "plan:核心套件契约非法")
    if "core_suite" not in plan or plan.get("core_suite") is None:
        return 0
    cs = plan.get("core_suite")
    if not isinstance(cs, dict):
        return fail(lines, "plan:core_suite 必须为对象", "plan:核心套件契约非法")

    bad = 0
    op = cs.get("op")
    if op not in _VALID_OPS:
        bad += fail(
            lines,
            f"plan:core_suite.op={op!r} 非法，须属于 {sorted(_VALID_OPS)}",
            "plan:核心套件契约非法",
        )
    if op in ("add", "modify"):
        runner_cmd = cs.get("runner_command")
        if not _is_nonempty_str(runner_cmd) or _is_noop_core_suite_command(runner_cmd):
            bad += fail(
                lines,
                f"plan:core_suite.runner_command={runner_cmd!r} 为空或空转假命令",
                "plan:核心套件契约非法",
            )
        case_paths = cs.get("case_paths")
        if not isinstance(case_paths, list) or len(case_paths) == 0:
            bad += fail(lines, "plan:core_suite.case_paths 必须为非空相对路径列表", "plan:核心套件契约非法")
        elif any(not _is_safe_core_suite_rel_path(p) for p in case_paths):
            bad += fail(lines, "plan:core_suite.case_paths 含非法或越界路径", "plan:核心套件契约非法")
        ci_manifests = cs.get("ci_manifests")
        if not isinstance(ci_manifests, list) or len(ci_manifests) == 0:
            bad += fail(lines, "plan:core_suite.ci_manifests 必须为非空相对路径列表", "plan:核心套件契约非法")
        elif any(not _is_safe_core_suite_rel_path(p) for p in ci_manifests):
            bad += fail(lines, "plan:core_suite.ci_manifests 含非法或越界路径", "plan:核心套件契约非法")
        if "ci_match_tokens" in cs and cs.get("ci_match_tokens") is not None:
            tokens = cs.get("ci_match_tokens")
            if not isinstance(tokens, list) or any(not _is_nonempty_str(t) for t in tokens):
                bad += fail(lines, "plan:core_suite.ci_match_tokens 须为非空字符串列表", "plan:核心套件契约非法")

    error = _policy_error(cs)
    if error:
        bad += fail(lines, f"plan:core_suite.{error}", "plan:核心套件契约非法")
    for key in ("min_mutation_kill_rate", "critical_ports", "applicable_scenarios"):
        if key in plan and cs.get(key) is not None and plan[key] != cs[key]:
            bad += fail(lines, f"plan:{key} 与 core_suite 冲突", "plan:核心套件契约非法")
    return bad


def _check_core_suite_repo_guards(
    plan: dict,
    eff_cs: dict | None,
    cs_self_bad: int,
    domains,
    root: Path | None,
    lines: list[str],
    is_v3: bool,
) -> int:
    if not is_v3 or root is None:
        return 0
    bad = 0
    golden_dir = root / "golden"
    if golden_dir.is_dir() and eff_cs is None and cs_self_bad == 0:
        has_golden_files = any(
            p.is_file() and p.name != ".DS_Store"
            for p in golden_dir.rglob("*")
        )
        if has_golden_files:
            cs_raw = plan.get("core_suite")
            cs_waive = cs_raw.get("waive_orphan_golden_reason") if isinstance(cs_raw, dict) else ""
            plan_waive = plan.get("waive_orphan_golden_reason")
            if not _is_nonempty_str(cs_waive) and not _is_nonempty_str(plan_waive):
                bad += fail(
                    lines,
                    "plan:仓库存在非空 golden/ 核心场景目录但未声明 core_suite CI 守护契约 (✗R45)",
                    "plan:核心套件契约非法",
                )

    if eff_cs is not None and cs_self_bad == 0:
        error = _policy_error(eff_cs)
        if error:
            return fail(lines, f"plan:core_suite.{error}", "plan:核心套件契约非法")
        all_touched_files: set[str] = set()
        if isinstance(domains, list):
            for dom in domains:
                if not isinstance(dom, dict):
                    continue
                for leaf in dom.get("leaves") or []:
                    if not isinstance(leaf, dict):
                        continue
                    for touch in leaf.get("touches") or []:
                        if isinstance(touch, str):
                            norm_t = _norm_rel_path(touch)
                            if norm_t:
                                all_touched_files.add(norm_t)
        ci_manifests = [
            _norm_rel_path(m)
            for m in (eff_cs.get("ci_manifests") or [])
            if isinstance(m, str) and _norm_rel_path(m)
        ]
        if not any(m in all_touched_files for m in ci_manifests):
            ci_ok, ci_err = verify_core_suite_ci_wiring(eff_cs, root)
            if not ci_ok:
                bad += fail(
                    lines,
                    f"plan:核心套件 CI 守护未接线: {ci_err} (✗R45)",
                    "plan:核心套件契约非法",
                )
    return bad


def _format_core_suite_posture(norm: dict, eff_cs: dict | None) -> str:
    if eff_cs is not None:
        base = (
            f"常驻核心端到端守护：已绑定持续集成核心套件"
            f"（受控核心路径 {len(eff_cs['case_paths'])} 项，"
            f"持续集成清单 {len(eff_cs['ci_manifests'])} 份"
        )
        rate = eff_cs.get("min_mutation_kill_rate")
        if rate is not None:
            base += f"，最低变异击杀门限 {int(round(rate * 100))}%"
        return base + "）"
    raw_cs = norm.get("core_suite")
    if isinstance(raw_cs, dict) and str(raw_cs.get("op") or "").strip() == "remove":
        return "常驻核心端到端守护：本次计划申请移除既有核心套件契约"
    return ""


def validate_plan(plan: dict, repo_root=None, change_dir=None) -> tuple[int, list[str]]:
    """对计划结构执行规划期静态校验，返回 (rc, verdict_lines)。"""
    lines: list[str] = []
    if isinstance(plan, dict) and _check_deprecated_v1(plan, lines):
        return 1, lines

    bad = _check_top_level(plan, lines)
    if not isinstance(plan, dict):
        return (1, lines) if bad else (0, lines)

    v3 = is_v3_plan(plan)
    root = _resolve_repo_root(repo_root, change_dir)
    cs_self_bad = _check_core_suite_contract(plan, lines)
    bad += cs_self_bad
    eff_cs = resolve_effective_core_suite(plan, repo_root=root) if cs_self_bad == 0 else None

    declared_symptoms: set[str] = set()
    symptom = plan.get("symptom")
    if isinstance(symptom, dict) and symptom:
        s_bad, declared_symptoms = _check_symptom(symptom, root, lines, is_v3=v3)
        bad += s_bad

    all_domain_ids: set[str] = set()
    all_leaf_ids: set[str] = set()
    domains = plan.get("domains")
    if isinstance(domains, list) and len(domains) > 0:
        d_bad, all_domain_ids, all_leaf_ids = _check_domains_and_leaves(
            domains,
            declared_symptoms,
            lines,
            is_v3=v3,
            root=root,
            allow_test_touches=bool(plan.get("allow_test_touches", False)),
            effective_core_suite=eff_cs,
        )
        bad += d_bad

    bad += _check_core_suite_repo_guards(plan, eff_cs, cs_self_bad, domains, root, lines, is_v3=v3)

    contracts = plan.get("contracts")
    if isinstance(contracts, list) and len(contracts) > 0:
        bad += _check_contracts(contracts, all_leaf_ids, lines)

    if isinstance(domains, list) and len(domains) > 0:
        bad += _check_dependencies(plan, domains, all_domain_ids, all_leaf_ids, lines, is_v3=v3)

    bad += _check_adrs_and_architecture(plan.get("adrs"), plan.get("architecture"), lines)
    bad += _check_core_logic(plan.get("core_logic"), lines)
    if isinstance(domains, list) and len(domains) > 0:
        bad += _check_delta_leaf_mapping(plan, all_leaf_ids, lines)
    if "design_brief" in plan and plan.get("design_brief") is not None:
        bad += _check_design_brief(
            plan.get("design_brief"),
            all_leaf_ids,
            lines,
            architecture=plan.get("architecture"),
            core_logic=plan.get("core_logic"),
            adrs=plan.get("adrs"),
        )
    if "model_binding" in plan and plan.get("model_binding") is not None:
        bad += _check_model_binding(plan.get("model_binding"), lines)

    if bad:
        return 1, lines
    ok(lines, f"plan:{plan.get('change', '-')} 规划校验通过", "plan:校验通过")
    return 0, lines


_ARCHIFY_ID_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*\Z")
_ARCHIFY_UNSAFE_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_OP_TO_ARCHIFY_CHANGE = {
    "add": "added",
    "modify": "modified",
    "remove": "removed",
    "keep": "unchanged",
}
_COMP_DATABASE_RE = re.compile(r"(storage|database|\bdb\b|_db|db_|state|ledger|store)")
_COMP_FRONTEND_RE = re.compile(r"(\bui\b|_ui|ui_|view|html|web|frontend|console)")
_COMP_SECURITY_RE = re.compile(r"(guard|auth|fence|security|gate|verify|verdict|antipattern)")
_COMP_BUS_RE = re.compile(r"(bus|queue|event|channel)")
_WRITE_OP_TOKENS = ("write", "mutate", "delete", "remove", "set", "put", "update", "append", "create")


def safe_archify_id(raw_id: str) -> str:
    """将实体 ID 规范化为满足 Archify 正则且长度 <= 80 的确定性 ID。"""
    text = str(raw_id)
    if _ARCHIFY_ID_RE.match(text) and len(text) <= 64:
        return text
    prefix = _ARCHIFY_UNSAFE_RE.sub("_", text).strip("_")
    if not prefix:
        prefix = "id"
    elif not ("a" <= prefix[0] <= "z" or "A" <= prefix[0] <= "Z"):
        prefix = f"id_{prefix}"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]
    prefix = prefix[:69].rstrip("_-") or "id"
    return f"{prefix}_{digest}"


def _norm_rel_path(path: str) -> str:
    norm = str(path or "").replace("\\", "/").strip()
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.rstrip("/")


def _sha256_file_hex(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _file_sha256_or_absent(path: Path) -> str:
    return _sha256_file_hex(path) if path.is_file() else "__ABSENT__"


def _git_output(repo_path: Path, args: list[str]) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_path), *args],
            capture_output=True,
            text=True,
        )
    except OSError:
        return False, ""
    if proc.returncode != 0:
        return False, ""
    return True, proc.stdout


def _candidate_changed_files_for_tree(
    repo_path: Path,
    base_commit: str,
    exclude_rel_cdir: str = "",
    git_top: Path | None = None,
) -> list[str]:
    resolved_repo = repo_path.resolve()
    top = git_top.resolve() if git_top is not None else resolved_repo
    sub_prefix = ""
    try:
        rel_sub = resolved_repo.relative_to(top).as_posix()
        if rel_sub and rel_sub != ".":
            sub_prefix = _norm_rel_path(rel_sub)
    except ValueError:
        top = resolved_repo
        sub_prefix = ""

    rel_cdir = _norm_rel_path(exclude_rel_cdir)
    if sub_prefix and (rel_cdir == sub_prefix or rel_cdir.startswith(sub_prefix + "/")):
        rel_cdir = rel_cdir[len(sub_prefix):].lstrip("/")

    scope_args = ["--", sub_prefix] if sub_prefix else []
    changed: set[str] = set()
    for git_args in (
        ["-c", "core.quotePath=false", "diff", "--name-only", base_commit, *scope_args],
        ["-c", "core.quotePath=false", "ls-files", "--others", "--exclude-standard", *scope_args],
    ):
        ok_out, raw_out = _git_output(top, git_args)
        if not ok_out:
            continue
        for raw in raw_out.splitlines():
            rel = _norm_rel_path(raw.strip().strip('"'))
            if sub_prefix:
                if rel == sub_prefix:
                    rel = ""
                elif rel.startswith(sub_prefix + "/"):
                    rel = rel[len(sub_prefix) + 1 :]
                else:
                    continue
            if rel:
                changed.add(rel)
    filtered: list[str] = []
    for rel in sorted(changed):
        if "__pycache__" in rel.split("/") or rel.endswith((".pyc", ".DS_Store")):
            continue
        if rel_cdir and (rel == rel_cdir or rel.startswith(rel_cdir + "/")):
            continue
        filtered.append(rel)
    return filtered


def compute_cand_tree_sha256(repo_root, base_commit: str, exclude_rel_cdir: str = "") -> str:
    """对工作树相对 base_commit 的文件状态计算确定性 SHA-256（与 ephemeral_engine 同源）。"""
    base = str(base_commit or "").strip()
    if not base or base == "NONE" or not repo_root:
        return "NONE"
    repo_path = Path(repo_root).resolve()
    if not repo_path.is_dir():
        return "NONE"
    top_ok, top_out = _git_output(repo_path, ["rev-parse", "--show-toplevel"])
    if not top_ok or not top_out.strip():
        return "NONE"
    git_top = Path(top_out.strip()).resolve()
    changed = _candidate_changed_files_for_tree(
        repo_path,
        base,
        exclude_rel_cdir=exclude_rel_cdir,
        git_top=git_top,
    )
    h = hashlib.sha256()
    h.update((base + "\n").encode("utf-8"))
    for rel in changed:
        tok = _file_sha256_or_absent(repo_path / rel)
        h.update(f"{rel}\0{tok}\n".encode("utf-8"))
    return h.hexdigest()


def _resolve_truth_repo_root(repo_root, cdir: Path) -> Path:
    if repo_root is not None:
        return Path(repo_root).resolve()
    for parent in (cdir, *cdir.parents):
        if parent.name == "changes" and parent.parent.name == "openspec" and parent.parent.parent != parent.parent:
            return parent.parent.parent.resolve()
    if cdir.is_dir():
        git_ok, git_top = _git_output(cdir, ["rev-parse", "--show-toplevel"])
        if git_ok and git_top.strip():
            return Path(git_top.strip()).resolve()
    return cdir.parent.resolve()


def _read_json_dict(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def compute_truth_envelope(change_dir, plan=None, repo_root=None) -> dict:
    """计算 6 键真源信封字典，缺省外部制品或非 Git 目录记为 NONE。"""
    cdir = Path(change_dir).resolve()
    plan_obj = load_plan(cdir) if plan is None else plan
    plan_sha = semantic_hash(plan_obj)
    ack_dig = review_ack_digest(plan_obj)

    repo = _resolve_truth_repo_root(repo_root, cdir)
    osmp_dir = cdir / ".osmp"
    lock_path = osmp_dir / "plan.lock.json"
    probe_path = osmp_dir / "probe.json"
    ce_path = osmp_dir / "counterexamples.json"

    lock_doc = _read_json_dict(lock_path)
    probe_doc = _read_json_dict(probe_path)

    base_commit = "NONE"
    for cand in (lock_doc.get("base_commit"), probe_doc.get("base_commit")):
        if _is_nonempty_str(cand) and cand.strip() != "NONE":
            base_commit = cand.strip()
            break
    if base_commit == "NONE" and repo.is_dir():
        head_ok, head_out = _git_output(repo, ["rev-parse", "HEAD"])
        if head_ok and head_out.strip():
            base_commit = head_out.strip()

    probe_sha = _sha256_file_hex(probe_path) if probe_path.is_file() else "NONE"
    ce_sha = _sha256_file_hex(ce_path) if ce_path.is_file() else "NONE"

    rel_cdir = ""
    try:
        rel_cdir = cdir.relative_to(repo).as_posix()
    except ValueError:
        rel_cdir = ""
    cand_sha = (
        compute_cand_tree_sha256(repo, base_commit, exclude_rel_cdir=rel_cdir)
        if base_commit != "NONE"
        else "NONE"
    )

    return {
        "plan_semantic_sha256": plan_sha,
        "ack_digest": ack_dig,
        "base_commit": base_commit,
        "probe_sha256": probe_sha,
        "cand_tree_sha256": cand_sha,
        "counterexamples_sha256": ce_sha,
    }


def _archify_component_type(mod: dict) -> str:
    text = f"{mod.get('id', '')} {mod.get('path_prefix', '')} {mod.get('role', '')}".lower()
    if _COMP_DATABASE_RE.search(text):
        return "database"
    if _COMP_FRONTEND_RE.search(text):
        return "frontend"
    if _COMP_SECURITY_RE.search(text):
        return "security"
    if _COMP_BUS_RE.search(text):
        return "messagebus"
    return "backend"


def _format_module_detail(mod: dict) -> str:
    role = strip_coding_noise(_clean_text(mod.get("role")))
    op_zh = _OP_LABELS.get(str(mod.get("op") or "keep"), str(mod.get("op") or "保留"))
    head = f"{role}（{op_zh}）" if role else f"{mod.get('id', '')}（{op_zh}）"
    ports = [p for p in (mod.get("ports") or []) if isinstance(p, dict)]
    if not ports:
        return head
    port_labels: list[str] = []
    for port in ports:
        p_name = _clean_text(port.get("name")) or "port"
        p_op = _OP_LABELS.get(str(port.get("op") or "keep"), str(port.get("op") or "保留"))
        brk = "・破坏性" if port.get("breaking") else ""
        port_labels.append(f"{p_name}（{p_op}{brk}）")
    return f"{head}；端口：{'、'.join(port_labels)}"


def _compact_archify_sublabel(mod: dict) -> str:
    raw_path = _clean_text(mod.get("path_prefix"))
    if raw_path:
        if len(raw_path) <= 14:
            return raw_path
        base = raw_path.rsplit("/", 1)[-1]
        if len(base) <= 14:
            return base
        stem = base.rsplit(".", 1)[0]
        if len(stem) <= 14:
            return stem
    role = _clean_text(mod.get("role"))
    if role:
        return role[:10] if len(role) > 10 else role
    return ""


def _build_archify_component(mod: dict, include_change: bool, snapshot_side: str = "merged") -> dict:
    raw_id = str(mod.get("id") or "")
    mod_op = str(mod.get("op") or "keep")
    ports = [p for p in (mod.get("ports") or []) if isinstance(p, dict)]
    has_breaking = any(bool(p.get("breaking")) for p in ports)
    comp: dict = {
        "id": safe_archify_id(raw_id),
        "type": _archify_component_type(mod),
        "label": raw_id or safe_archify_id(raw_id),
        "detail": _format_module_detail(mod),
    }
    sublabel = _compact_archify_sublabel(mod)
    if sublabel:
        comp["sublabel"] = sublabel
    if snapshot_side == "base":
        if mod_op == "modify":
            comp["tag"] = "baseline"
        elif mod_op == "remove":
            comp["tag"] = "remove"
    elif snapshot_side == "head":
        if has_breaking:
            comp["tag"] = "breaking"
        elif mod_op == "modify":
            comp["tag"] = "modified"
        elif mod_op == "add":
            comp["tag"] = "add"
    else:
        if has_breaking:
            comp["tag"] = "breaking"
        elif mod_op != "keep":
            comp["tag"] = mod_op
    if include_change:
        comp["change"] = _OP_TO_ARCHIFY_CHANGE.get(mod_op, "unchanged")
    return comp


def _placeholder_component() -> dict:
    return {
        "id": safe_archify_id("empty_topology_placeholder"),
        "type": "backend",
        "label": "(no modules)",
        "detail": "topology snapshot contains zero modules in this state",
    }


def _edge_variant(
    edge_op: str,
    src_mod: dict | None,
    dst_mod: dict | None,
    is_implicit: bool = False,
    snapshot_side: str = "merged",
) -> str:
    if is_implicit:
        return "dashed"
    is_sec = (
        (dst_mod is not None and _archify_component_type(dst_mod) == "security")
        or (src_mod is not None and _archify_component_type(src_mod) == "security")
    )
    if snapshot_side == "base":
        if edge_op == "modify":
            return "dashed" if is_sec else "default"
        return "security" if is_sec else "default"
    if snapshot_side == "head":
        if edge_op in ("add", "modify"):
            return "security" if is_sec else "emphasis"
        return "security" if is_sec else "default"
    if is_sec:
        return "security"
    if edge_op in ("add", "modify"):
        return "emphasis"
    return "default"


def _build_archify_connection(
    edge: dict,
    edge_id: str,
    mod_by_id: dict[str, dict],
    include_change: bool,
    snapshot_side: str = "merged",
) -> dict:
    src = str(edge.get("from") or "")
    dst = str(edge.get("to") or "")
    contract = str(edge.get("contract") or "")
    eop = str(edge.get("op") or "keep")
    reason = str(edge.get("reason") or "")
    leaves = ",".join(str(x) for x in (edge.get("leaves") or []) if _is_nonempty_str(x))
    conn: dict = {
        "id": edge_id,
        "from": safe_archify_id(src),
        "to": safe_archify_id(dst),
        "variant": _edge_variant(eop, mod_by_id.get(src), mod_by_id.get(dst), snapshot_side=snapshot_side),
        "detail": f"{src} -> {dst} | contract={contract} | op={eop} | reason={reason} | leaves={leaves}",
    }
    # 完整契约名与说明置入 detail，避免自动布局长边标签与节点重叠
    if include_change:
        conn["change"] = _OP_TO_ARCHIFY_CHANGE.get(eop, "unchanged")
    return conn


def _assign_edge_ids(edges: list[dict]) -> list[tuple[str, dict]]:
    seen: set[str] = set()
    assigned: list[tuple[str, dict]] = []
    for idx, edge in enumerate(edges):
        src = str(edge.get("from") or "")
        dst = str(edge.get("to") or "")
        contract = str(edge.get("contract") or "")
        base_id = safe_archify_id(f"edge_{src}_{dst}_{contract}")
        if base_id in seen:
            base_id = safe_archify_id(f"edge_{src}_{dst}_{contract}_{idx}")
        seen.add(base_id)
        assigned.append((base_id, edge))
    return assigned


def _map_symbol_to_module(
    sym_id: str,
    sym_file: str,
    modules: list[dict],
    explicit_sym_map: dict[str, str],
) -> str | None:
    if sym_id in explicit_sym_map:
        return explicit_sym_map[sym_id]
    if ":" in sym_id:
        _, sym_name = sym_id.rsplit(":", 1)
        if sym_name in explicit_sym_map:
            return explicit_sym_map[sym_name]
    file_norm = _norm_rel_path(sym_file or (sym_id.split(":", 1)[0] if ":" in sym_id else ""))
    if not file_norm:
        return None
    best_mod: str | None = None
    best_len = -1
    for mod in modules:
        prefix = _norm_rel_path(str(mod.get("path_prefix") or ""))
        if not prefix:
            continue
        if file_norm == prefix or file_norm.startswith(prefix + "/"):
            if len(prefix) > best_len:
                best_len = len(prefix)
                best_mod = str(mod.get("id") or "")
    return best_mod or None


def _derive_implicit_probe_edges(
    modules: list[dict],
    declared_edges: list[dict],
    probe: dict | None,
) -> list[dict]:
    if not isinstance(probe, dict):
        return []
    graph = probe.get("graph")
    if not isinstance(graph, dict):
        return []

    explicit_sym_map: dict[str, str] = {}
    for mod in modules:
        mid = str(mod.get("id") or "")
        if not mid:
            continue
        for port in mod.get("ports") or []:
            if not isinstance(port, dict):
                continue
            for sym in port.get("symbols") or []:
                if _is_nonempty_str(sym):
                    explicit_sym_map.setdefault(sym.strip(), mid)

    sym_to_file: dict[str, str] = {}
    for item in graph.get("symbols") or []:
        if isinstance(item, dict) and _is_nonempty_str(item.get("id")):
            sym_to_file[item["id"].strip()] = str(item.get("file") or "")

    def resolve_mod(sym_id: str) -> str | None:
        return _map_symbol_to_module(sym_id, sym_to_file.get(sym_id, ""), modules, explicit_sym_map)

    implicit: list[dict] = []
    seen_keys: set[tuple[str, str, str, str]] = set()

    channel_entries: dict[str, list[tuple[str, str, str]]] = {}
    for rw in graph.get("state_rw") or []:
        if not isinstance(rw, dict):
            continue
        sym_id = str(rw.get("symbol") or "").strip()
        channel = str(rw.get("channel") or "").strip()
        op = str(rw.get("op") or "").strip().lower()
        if not sym_id or not channel:
            continue
        mid = resolve_mod(sym_id)
        if not mid:
            continue
        channel_entries.setdefault(channel, []).append((mid, op, sym_id))

    for channel in sorted(channel_entries):
        entries = channel_entries[channel]
        mods_in_channel = sorted({m for m, _, _ in entries})
        if len(mods_in_channel) < 2:
            continue
        writers: dict[str, list[str]] = {}
        readers: dict[str, list[str]] = {}
        for mid, op, sym_id in entries:
            is_write = any(tok in op for tok in _WRITE_OP_TOKENS)
            target = writers if is_write else readers
            target.setdefault(mid, [])
            if sym_id not in target[mid]:
                target[mid].append(sym_id)
        pairs: list[tuple[str, str]] = []
        if writers and readers:
            for wm in sorted(writers):
                for rm in sorted(readers):
                    if wm != rm:
                        pairs.append((wm, rm))
        if not pairs:
            for i, m1 in enumerate(mods_in_channel):
                for m2 in mods_in_channel[i + 1:]:
                    pairs.append((m1, m2))
        for src_m, dst_m in sorted(set(pairs)):
            key = ("state_rw", src_m, dst_m, channel)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            implicit.append({
                "id": safe_archify_id(f"probe_state_{src_m}_{dst_m}_{channel}"),
                "from": src_m,
                "to": dst_m,
                "channel": channel,
                "kind": "state_rw",
                "writer_symbols": sorted(writers.get(src_m, [])),
                "reader_symbols": sorted(readers.get(dst_m, [])),
                "source": "probe",
            })

    declared_active = {
        (str(e.get("from") or ""), str(e.get("to") or ""))
        for e in declared_edges
        if e.get("op") != "remove"
    }
    for raw_edge in graph.get("call_edges") or []:
        if not isinstance(raw_edge, (list, tuple)) or len(raw_edge) != 2:
            continue
        src_sym, dst_sym = str(raw_edge[0] or "").strip(), str(raw_edge[1] or "").strip()
        src_m = resolve_mod(src_sym)
        dst_m = resolve_mod(dst_sym)
        if not src_m or not dst_m or src_m == dst_m:
            continue
        if (src_m, dst_m) in declared_active:
            continue
        chan = f"call:{src_sym}->{dst_sym}"
        key = ("call_edge", src_m, dst_m, chan)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        implicit.append({
            "id": safe_archify_id(f"probe_call_{src_m}_{dst_m}_{chan}"),
            "from": src_m,
            "to": dst_m,
            "channel": chan,
            "kind": "call_edge",
            "writer_symbols": [src_sym],
            "reader_symbols": [dst_sym],
            "source": "probe",
        })

    return implicit


def _build_implicit_connection(imp: dict) -> dict:
    src = imp["from"]
    dst = imp["to"]
    chan = imp["channel"]
    kind = imp["kind"]
    w_syms = ",".join(imp.get("writer_symbols") or [])
    r_syms = ",".join(imp.get("reader_symbols") or [])
    return {
        "id": imp["id"],
        "from": safe_archify_id(src),
        "to": safe_archify_id(dst),
        "variant": "dashed",
        "change": "added",
        "detail": (
            f"probe implicit {kind}: {src} -> {dst} | channel={chan} "
            f"| writers={w_syms} | readers={r_syms}"
        ),
    }


def _build_archify_spec(
    title: str,
    output_name: str,
    components: list[dict],
    connections: list[dict],
) -> dict:
    comp_list = list(components) if components else [_placeholder_component()]
    comp_ids = {c["id"] for c in comp_list}
    valid_conns = [c for c in connections if c["from"] in comp_ids and c["to"] in comp_ids]
    spec: dict = {
        "schema_version": 1,
        "diagram_type": "architecture",
        "meta": {
            "title": title,
            "output": output_name,
        },
        "layout": {
            "mode": "auto",
        },
        "components": comp_list,
    }
    if valid_conns:
        spec["connections"] = valid_conns
    return spec


def _count_ops(items: list[dict]) -> dict[str, int]:
    buckets = {"added": 0, "modified": 0, "removed": 0, "keep": 0}
    for item in items:
        if not isinstance(item, dict):
            continue
        op = str(item.get("op") or "keep")
        if op == "add":
            buckets["added"] += 1
        elif op == "modify":
            buckets["modified"] += 1
        elif op == "remove":
            buckets["removed"] += 1
        else:
            buckets["keep"] += 1
    return buckets


def _build_one_hop_subgraphs(
    change_name: str,
    modules: list[dict],
    mod_by_id: dict[str, dict],
    assigned_edges: list[tuple[str, dict]],
    implicit_edges: list[dict],
    state_ownership: list[dict],
) -> list[dict]:
    changed_mods: set[str] = set()
    for mod in modules:
        mid = str(mod.get("id") or "")
        if not mid:
            continue
        if mod.get("op", "keep") != "keep":
            changed_mods.add(mid)
            continue
        if any(isinstance(p, dict) and (p.get("op", "keep") != "keep" or p.get("breaking")) for p in (mod.get("ports") or [])):
            changed_mods.add(mid)
    for st in state_ownership:
        if isinstance(st, dict) and st.get("op", "keep") != "keep":
            owner = str(st.get("owner_module") or "")
            if owner in mod_by_id:
                changed_mods.add(owner)
    for _, edge in assigned_edges:
        if edge.get("op", "keep") != "keep":
            for end in (str(edge.get("from") or ""), str(edge.get("to") or "")):
                if end in mod_by_id:
                    changed_mods.add(end)
    for imp in implicit_edges:
        for end in (imp["from"], imp["to"]):
            if end in mod_by_id:
                changed_mods.add(end)

    if not changed_mods:
        return []

    adj: dict[str, set[str]] = {mid: set() for mid in mod_by_id}
    for _, edge in assigned_edges:
        src, dst = str(edge.get("from") or ""), str(edge.get("to") or "")
        if src in adj and dst in adj and src != dst:
            adj[src].add(dst)
            adj[dst].add(src)
    for imp in implicit_edges:
        src, dst = imp["from"], imp["to"]
        if src in adj and dst in adj and src != dst:
            adj[src].add(dst)
            adj[dst].add(src)

    visited: set[str] = set()
    components: list[list[str]] = []
    for seed in sorted(changed_mods):
        if seed in visited:
            continue
        queue = [seed]
        visited.add(seed)
        comp: list[str] = []
        while queue:
            cur = queue.pop(0)
            comp.append(cur)
            for nxt in sorted(adj.get(cur, ())):
                if nxt in changed_mods and nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        components.append(sorted(comp))

    subgraphs: list[dict] = []
    for comp_changed in components:
        changed_set = set(comp_changed)
        neighbor_set: set[str] = set()
        for mid in comp_changed:
            for nxt in adj.get(mid, ()):
                if nxt not in changed_set:
                    neighbor_set.add(nxt)
        neighbors = sorted(neighbor_set)
        sub_node_ids = sorted(changed_set | neighbor_set)
        sub_node_set = set(sub_node_ids)

        sub_id = safe_archify_id(f"subgraph_{'_'.join(comp_changed)}")
        sub_comps = [_build_archify_component(mod_by_id[mid], include_change=True) for mid in sub_node_ids]
        sub_conns: list[dict] = []
        for edge_id, edge in assigned_edges:
            src, dst = str(edge.get("from") or ""), str(edge.get("to") or "")
            if src in sub_node_set and dst in sub_node_set and (src in changed_set or dst in changed_set):
                sub_conns.append(_build_archify_connection(edge, edge_id, mod_by_id, include_change=True))
        sub_implicit: list[str] = []
        for imp in implicit_edges:
            src, dst = imp["from"], imp["to"]
            if src in sub_node_set and dst in sub_node_set and (src in changed_set or dst in changed_set):
                sub_conns.append(_build_implicit_connection(imp))
                if imp["channel"] not in sub_implicit:
                    sub_implicit.append(imp["channel"])
        sub_implicit.sort()
        title = f"{change_name} 1-Hop: {', '.join(comp_changed)}"
        sub_spec = _build_archify_spec(
            title=title,
            output_name=f"{sub_id}.architecture.html",
            components=sub_comps,
            connections=sub_conns,
        )
        subgraphs.append({
            "id": sub_id,
            "title": title,
            "changed_modules": comp_changed,
            "neighbor_modules": neighbors,
            "implicit_channels": sub_implicit,
            "archify_spec": sub_spec,
        })
    return subgraphs


def _clip_brief_text(text: str, limit: int) -> str:
    cleaned = strip_coding_noise(text)
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


_COLLOQUIAL_CLAUSE_RE = re.compile(
    r"^(?:ok|okay|好的?|嗯+|没问题|当然|都同意|我?都同意|我?都赞同|追问卡的建议我都同意|就这样定?|可以了?)$",
    re.IGNORECASE,
)
_COLLOQUIAL_PREFIX_RE = re.compile(
    r"^(?:ok|okay|好的?|嗯+)(?:[，,\s]+(?:当然|没问题|好))?[，,\s]*",
    re.IGNORECASE,
)
_COLLOQUIAL_SUFFIX_RE = re.compile(
    r"(?:[；;，,\s]+(?:追问卡的建议我都同意|我?都同意|我?都赞同|没问题|就这样定?|可以了?|ok|okay))+$",
    re.IGNORECASE,
)
_PAREN_ENUM_RE = re.compile(r"[（(][^（）()]*[①②③④⑤⑥⑦⑧⑨⑩][^（）()]*[）)]")
_PAREN_LONG_LIST_RE = re.compile(r"[（(][^（）()]{10,}[）)]")
_LEADING_NO_RE = re.compile(r"^(?:不会|不能|不可|不)\s*[—\-－:：，,、]+\s*")
_NODE_ROLE_PREFIX_RE = re.compile(
    r"^(?:分叉判据|路径切换|状态跃迁|前提|守恒|核心判据|新路径|旧路径|输入前提|边界不变量)[：:]\s*"
)
_NODE_MODIFIER_PREFIX_RE = re.compile(
    r"^(?:围绕关键分叉点|规划期|审阅期|运行期|执行期|网页主视口|主视口|人类在|系统在|智能体在|在主视口|继续在|将每项|通过|基于|按新设计)"
)
_NODE_WEAK_ADJ_TAIL = ("高层", "底层", "核心", "关键", "唯一", "默认", "全部", "新", "旧", "静", "动")
_NODE_TRAIL_JUNK_CHARS = set("的与和及并或、＋+-/：:；;，,（(分负于至在从由将把对往向是")


def _strip_colloquial_and_parens(text: str, strip_leading_no: bool = False) -> str:
    s = strip_coding_noise(_clean_text(text))
    if not s:
        return ""
    s = _PAREN_ENUM_RE.sub("", s)
    # 若括号内包含多项列举或说明过长（易触发半截括号），统一剥离，保留主干。
    s = _PAREN_LONG_LIST_RE.sub("", s)
    # 剥离未闭合的残余括号片段。
    s = re.sub(r"[（(][^（）()]*$", "", s)
    s = _COLLOQUIAL_PREFIX_RE.sub("", s)
    s = _COLLOQUIAL_SUFFIX_RE.sub("", s)
    if strip_leading_no:
        s = _LEADING_NO_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip(" \t\r\n；;，,、：:")
    return s


def _ensure_complete_period(sentence: str) -> str:
    s = sentence.strip(" \t\r\n，,、：:；;…")
    s = re.sub(r"\.{2,}$", "", s).rstrip(" \t\r\n，,、：:；;…")
    if not s:
        return ""
    if s[-1] not in "。！？!?":
        s += "。"
    return s


def _extract_clean_complete_sentence(
    text: str,
    max_len: int = 72,
    strip_leading_no: bool = False,
) -> str:
    """提炼完整干净的中文主干句：剔除口语确认词与括号长枚举，按句/分句边界收尾并加句号，绝不输出半截省略号。"""
    cleaned = _strip_colloquial_and_parens(text, strip_leading_no=strip_leading_no)
    if not cleaned:
        return ""

    raw_segs = [seg.strip(" \t，,、：:") for seg in re.split(r"[。！？!?；;]+", cleaned) if seg.strip(" \t，,、：:")]
    segs = [seg for seg in raw_segs if not _COLLOQUIAL_CLAUSE_RE.match(seg) and len(seg) >= 4]
    candidate = segs[0] if segs else cleaned
    candidate = _COLLOQUIAL_PREFIX_RE.sub("", candidate)
    candidate = _COLLOQUIAL_SUFFIX_RE.sub("", candidate).strip(" \t，,、：:")
    if not candidate:
        return ""

    # 若句首是“核心主题：展开长清单”，优先提炼冒号前完整主干句。
    colon_pos = -1
    for sep in ("：", ":"):
        pos = candidate.find(sep)
        if pos != -1 and (colon_pos == -1 or pos < colon_pos):
            colon_pos = pos
    if colon_pos >= 8 and colon_pos <= max_len:
        head = candidate[:colon_pos].strip(" \t，,、：:")
        if len(head) >= 8:
            return _ensure_complete_period(head)

    if len(candidate) <= max_len:
        return _ensure_complete_period(candidate)

    # 超长单句按分句边界干净收尾，绝不截断在半个词或半个括号内。
    budget = max(12, max_len - 1)
    clauses = re.split(r"([，,、])", candidate)
    acc = ""
    best = ""
    for part in clauses:
        if not part:
            continue
        if part in "，,、":
            if acc and len(acc) <= budget:
                best = acc
            acc += part
        else:
            if len(acc) + len(part) <= budget:
                acc += part
                best = acc
            else:
                break
    if best and len(best) >= 8:
        return _ensure_complete_period(best)

    # 兜底仍无逗号边界时，向后退回首个完整中文子串并剔除悬空虚字，不加省略号。
    head = candidate[:budget].rstrip(" \t，,、：:")
    while len(head) > 8 and head[-1] in _NODE_TRAIL_JUNK_CHARS:
        head = head[:-1].rstrip()
    return _ensure_complete_period(head or candidate[:budget])


def _extract_pain_point_sentence(
    quote_parts: list[str],
    fallback: str,
    max_len: int = 68,
) -> str:
    """从多条用户原话中挑出最具信息量的完整痛点陈述句，跳过口语确认与元指令问句。"""
    pain_hits = ("难", "多", "铺开", "冗长", "混淆", "缺失", "乱", "挤", "慢", "失步", "报错", "失败", "无法", "崩", "溢", "重", "高", "不", "太")
    meta_noise = ("review", "是否", "偏差", "预期", "细化", "完善", "讨论")
    candidates: list[tuple[int, int, str]] = []
    idx = 0
    for q in quote_parts:
        raw = _strip_colloquial_and_parens(q)
        if not raw:
            continue
        for seg in re.split(r"[。！？!?；;]+", raw):
            s = _COLLOQUIAL_PREFIX_RE.sub("", seg)
            s = _COLLOQUIAL_SUFFIX_RE.sub("", s).strip(" \t，,、：:")
            if len(s) < 8 or _COLLOQUIAL_CLAUSE_RE.match(s):
                continue
            score = 0
            for tok in pain_hits:
                if tok in s:
                    score += 2
            lower_s = s.lower()
            for tok in meta_noise:
                if tok in lower_s:
                    score -= 4
            if "？" in seg or "?" in seg:
                score -= 3
            if 12 <= len(s) <= max_len:
                score += 3
            candidates.append((score, -idx, s))
            idx += 1
    if candidates:
        candidates.sort(reverse=True)
        chosen = _extract_clean_complete_sentence(candidates[0][2], max_len=max_len)
        if chosen:
            return chosen
    return _extract_clean_complete_sentence(fallback, max_len=max_len)


def _split_non_bigram_sep(text: str, seps: str) -> list[str]:
    """按给定单字符分隔符切分中文词组，但跳过双字实词内部（如并排/并行/参与）。"""
    parts: list[str] = []
    buf: list[str] = []
    n = len(text)
    for i, ch in enumerate(text):
        if ch in seps:
            prev_bg = text[i - 1 : i + 1] if i > 0 else ""
            next_bg = text[i : i + 2]
            if prev_bg in _TRIM_BOUNDARY_SKIP_BIGRAMS or next_bg in _TRIM_BOUNDARY_SKIP_BIGRAMS:
                buf.append(ch)
                continue
            seg = "".join(buf).strip(" \t，,、：:；;＋+-")
            if seg:
                parts.append(seg)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip(" \t，,、：:；;＋+-")
    if tail:
        parts.append(tail)
    return parts


_DISPLAY_WORD_RE = re.compile(r"[A-Za-z0-9_$.{}\-]+|.", re.S)
_DISPLAY_EDGE_JUNK = " \t=:：,，;；、/|-"


def display_width(text: str, ascii_w: float = 0.55) -> float:
    return sum(ascii_w if ord(ch) < 128 else 1.0 for ch in text)


def fit_display_width(text: str, budget: float, ascii_w: float = 0.55, skip_words: bool = True) -> str:
    """按显示宽度（中文=1）收束，英文标识符整词保留或整词舍弃，绝不劈成半截。"""
    out: list[str] = []
    acc = 0.0
    skipped = False
    drop_ws = False
    for tok in _DISPLAY_WORD_RE.findall(text):
        if drop_ws and tok.isspace():
            continue
        drop_ws = False
        w = display_width(tok, ascii_w)
        if acc + w <= budget + 1e-9:
            out.append(tok)
            acc += w
            continue
        if len(tok) > 1 and skip_words and not skipped and out:
            skipped = True
            drop_ws = True
            while out and out[-1].isspace():
                acc -= display_width(out.pop(), ascii_w)
            continue
        tail = 0
        while tail < len(out) and "\u4e00" <= out[-1 - tail] <= "\u9fff":
            tail += 1
        if 0 < tail <= 3 and tail < len(out) and "\u4e00" <= tok[0] <= "\u9fff":
            del out[-tail:]
        break
    res = "".join(out).strip(_DISPLAY_EDGE_JUNK)
    if res:
        return res
    out = []
    acc = 0.0
    for ch in text:
        acc += display_width(ch, ascii_w)
        if acc > budget + 1e-9:
            break
        out.append(ch)
    head = "".join(out)
    if len(head) < len(text) and re.match(r"[A-Za-z0-9_]", text[len(head)]):
        cuts = [m.start() for m in re.finditer(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[_.\-])", head) if m.start() >= 3]
        if cuts:
            head = head[: cuts[-1]]
    return head.strip(_DISPLAY_EDGE_JUNK)


def clip_display(text: str, budget: float, ellipsis: str = "…") -> str:
    if display_width(text) <= budget:
        return text
    head = fit_display_width(text, max(1.0, budget - 1), skip_words=False)
    return (head.rstrip() + ellipsis) if head else text[: max(1, int(budget))] + ellipsis


def _node_label(obj, key: str, raw: str, max_chars: int, is_question: bool = False) -> str:
    authored = obj.get(key) if isinstance(obj, dict) else None
    if _is_nonempty_str(authored):
        lbl = authored.strip().rstrip("？?")
        return (lbl + "?") if is_question else lbl
    return _compact_node_phrase(raw, max_chars=max_chars, is_question=is_question)


def _compact_node_phrase(
    text: str,
    max_chars: int = 8,
    is_question: bool = False,
) -> str:
    """为图节点提炼完整、无修饰前缀、无残字的紧凑中文核心词组（绝不硬劈词语或加省略号）。"""
    eff_max = max(3, max_chars - 1) if is_question else max(3, max_chars)
    cleaned = strip_coding_noise(_clean_text(text)).strip(" \t\r\n。；;，,、：:？?")
    if not cleaned:
        return "关键判定?" if is_question else "核心节点"

    # 先抽取结构化句式内的引号核心词干。
    m_fork = _SEMANTIC_FORK_RE.search(cleaned)
    if m_fork:
        cleaned = m_fork.group(1).strip()
    m_switch = _SEMANTIC_SWITCH_RE.search(cleaned)
    if m_switch:
        cleaned = m_switch.group(1).strip()
    m_tr = _SEMANTIC_TRANSITION_RE.search(cleaned)
    if m_tr:
        cleaned = m_tr.group(1).strip()

    cleaned = _NODE_ROLE_PREFIX_RE.sub("", cleaned)
    cleaned = re.sub(r"[（(][^（）()]*[）)]", "", cleaned)
    cleaned = re.sub(r"[（(][^（）()]*$", "", cleaned)
    cleaned = cleaned.replace("？", "").replace("?", "").strip(" \t。；;，,、：:")

    # 若含冒号“主题：详述”，优先取冒号前完整核心主题。
    m_colon = _SEMANTIC_COLON_SPLIT_RE.match(cleaned)
    if m_colon and len(m_colon.group(1).strip()) >= 4:
        cleaned = m_colon.group(1).strip()

    # 若含“A下完成B”句式（如“低认知负荷下完成高层方向与核心算法拍板签字，或以…”），只看主句并凝练核心动作。
    main_clause = re.split(r"[，,；;]", cleaned, maxsplit=1)[0].strip()
    m_done = re.search(r"(.{2,10})下完成(.+)", main_clause)
    if m_done:
        cond = _NODE_MODIFIER_PREFIX_RE.sub("", m_done.group(1)).strip()
        cond = cond.replace("低认知负荷", "低负荷")
        tail_parts = _split_non_bigram_sep(m_done.group(2), "与及和或、")
        act = tail_parts[-1] if tail_parts else m_done.group(2).strip()
        act = act.replace("高层方向", "").replace("核心算法", "") if len(cond) + len(act) > eff_max else act
        if len(act) > eff_max and len(act) >= 4:
            act = act[-4:]
        combo = (cond + act).strip()
        if 3 <= len(combo) <= eff_max:
            return (combo + "?") if is_question else combo
        if 3 <= len(act) <= eff_max:
            return (act + "?") if is_question else act

    # 先截取首主干分句，避免后续“，或…”/“，但…”从句夺走主语核心。
    if len(main_clause) >= 4 and len(cleaned) > eff_max:
        cleaned = main_clause

    # 剥除常见前缀修饰语（保留否定词与语义核心词干）。
    for _ in range(3):
        nxt = _NODE_MODIFIER_PREFIX_RE.sub("", cleaned).strip(" \t，,、：:")
        if nxt == cleaned or len(nxt) < 4:
            break
        cleaned = nxt

    if display_width(cleaned) <= eff_max:
        res = cleaned.rstrip("的与和及并或、")
        res = res or cleaned[:eff_max]
        return (res + "?") if is_question else res

    # 若含紧凑“A并B”串联动作（如“静态去噪并导出紧凑拓扑…”且前段 <= 5 字），优先取结果性动作 B。
    bing_parts = _split_non_bigram_sep(cleaned, "并")
    if len(bing_parts) == 2 and len(bing_parts[0]) <= 5 and len(bing_parts[1]) >= 4:
        cleaned = bing_parts[1].strip()
        if len(cleaned) <= eff_max:
            res = cleaned.rstrip("的与和及并或、")
            return (res + "?") if is_question else res

    # 常见可省冗余方向词/程度词压缩。
    for old_w, new_w in (
        ("左右并排", "并排"),
        ("低认知负荷", "低负荷"),
        ("三要素机理卡", "机理卡"),
        ("唯一默认折叠", "折叠"),
        ("底层契约", "契约"),
        ("核心算法", "算法"),
        ("网页主视口", "主视口"),
        ("源代码", "代码"),
        ("两百余屏", "百屏"),
        ("两百屏", "长"),
        ("调整计划", "调"),
        ("计划契约中", ""),
    ):
        if len(cleaned) > eff_max and old_w in cleaned:
            cand = cleaned.replace(old_w, new_w)
            if len(cand) >= 4:
                cleaned = cand

    if len(cleaned) <= eff_max:
        res = cleaned.rstrip("的与和及并或、")
        return (res + "?") if is_question else res

    # 按连词与标点切分，优先首/名词中心词完整的 4..eff_max 分句（跳过“四幕高层”等形容词尾残段）。
    segs = _split_non_bigram_sep(cleaned, "与及和或、，,＋+")
    if len(segs) >= 2:
        norm_segs: list[str] = []
        for seg in segs:
            s_clean = seg
            for _ in range(2):
                nxt = _NODE_MODIFIER_PREFIX_RE.sub("", s_clean).strip()
                if nxt == s_clean or len(nxt) < 4:
                    break
                s_clean = nxt
            for old_w, new_w in (("左右并排", "并排"), ("低认知负荷", "低负荷"), ("底层契约", "契约")):
                if len(s_clean) > eff_max and old_w in s_clean:
                    s_clean = s_clean.replace(old_w, new_w)
            s_clean = s_clean.rstrip("的与和及并或、")
            if s_clean:
                norm_segs.append(s_clean)
        # 首选完整长度合规且不以弱形容词结尾的分句（如跳过“四幕高层”而选“核心算法审阅台”/“审阅台”）。
        for sc in norm_segs:
            if 4 <= len(sc) <= eff_max and not sc.endswith(_NODE_WEAK_ADJ_TAIL):
                return (sc + "?") if is_question else sc
        for sc in norm_segs:
            if 4 <= len(sc) <= eff_max:
                if len(sc) <= 4 and sc.endswith(_NODE_WEAK_ADJ_TAIL) and len(norm_segs) >= 2:
                    # 取下一分句尾部中心名词短语与前半前缀合并尝试（如 四幕 + 审阅台）。
                    nxt_tail = norm_segs[1]
                    for strip_head in ("核心算法", "底层", "高层", "关键", "唯一"):
                        if nxt_tail.startswith(strip_head) and len(nxt_tail) - len(strip_head) >= 2:
                            nxt_tail = nxt_tail[len(strip_head):]
                            break
                    merged = sc[:2] + nxt_tail
                    if 4 <= len(merged) <= eff_max:
                        return (merged + "?") if is_question else merged
                return (sc + "?") if is_question else sc
        first = norm_segs[0] if norm_segs else segs[0]
        for pref in ("源头校验", "规划源头", "源头", "高层", "网页", "默认", "继续", "直接", "彻底", "自动", "将每项", "在"):
            if first.startswith(pref) and 4 <= len(first) - len(pref) <= eff_max:
                res = first[len(pref):].rstrip("的与和及并或、")
                return (res + "?") if is_question else res
        cleaned = first

    # 最后仅按完整中文字符边界收束（先去虚字前缀/后缀，绝不加省略号制造半截残词感）。
    for pref in ("源头校验", "规划源头", "单轴同序", "规划", "源头", "网页", "高层", "默认", "自动", "静态", "继续", "直接", "将", "在"):
        if len(cleaned) > eff_max and cleaned.startswith(pref) and len(cleaned) - len(pref) >= 4:
            cleaned = cleaned[len(pref):]
    if display_width(cleaned) <= eff_max:
        res = cleaned.rstrip("的与和及并或、")
        return (res + "?") if is_question else res

    if re.search(r"[A-Za-z]{3}", cleaned):
        res = fit_display_width(cleaned, eff_max).rstrip("的与和及并或、") or cleaned[:eff_max]
        return (res + "?") if is_question else res

    cut = eff_max
    while cut >= 4 and cut < len(cleaned) and cleaned[cut - 1 : cut + 1] in _TRIM_COMMON_BIGRAMS:
        cut -= 1
    head = cleaned[:cut]
    while len(head) > 4 and head[-1] in _NODE_TRAIL_JUNK_CHARS:
        head = head[:-1]
    res = head or cleaned[:eff_max]
    return (res + "?") if is_question else res


_TRIM_BOUNDARY_CHARS = "与及和并或、＋+"
_TRIM_BOUNDARY_SKIP_BIGRAMS = frozenset({
    "并排", "并行", "并发", "并列", "并入", "并存", "并轨", "并联",
    "合并", "归并", "一并", "兼并", "并且",
    "和解", "和平", "总和", "求和", "饱和", "温和", "柔和", "亲和",
    "参与", "赋予", "给予", "授予", "赠与", "相与", "付与",
    "涉及", "提及", "波及", "触及", "以及",
    "或者", "和或",
})
_TRIM_TRAILING_FRAGMENTS = set("与和及并或的在从由将把对往向于至右左字数网预删快契算背常唯设提新零分负")
_TRIM_COMMON_BIGRAMS = frozenset({
    "网页", "预算", "删除", "契约", "算法", "背景", "常驻", "唯一", "设计",
    "快捷", "四幕", "视图", "编译", "简报", "门控", "分层", "校验", "状态",
    "草稿", "批注", "按钮", "模块", "边界", "结构", "收敛", "折叠", "附录",
    "流程", "分叉", "主视", "信息", "披露", "粒度", "规划", "源头", "静态",
    "去噪", "拓扑", "核心", "要素", "机理", "兼容", "投影", "底座", "职责",
    "切换", "跃迁", "判据", "前提", "守恒", "回收", "回退", "落盘", "签字",
    "编码", "工单", "同序", "三要", "负荷", "拍板", "噪音", "切片", "大表",
    "分层", "分离", "认知", "表达", "画布",
})
_ROLE_PREFIX_RE = re.compile(r"^(?:分叉判据|路径切换|状态跃迁|前提|守恒)：")


def _smart_trim_zh(text: str, max_len: int) -> str:
    """自然语义收束中文短标题：优先连词/标点边界，确需截断时避开双字词中间并附省略号。"""
    s = _clean_text(text).strip(" \t\r\n。；;，,、：:？?")
    if not s or max_len <= 0:
        return ""
    for open_p, close_p in (("（", "）"), ("(", ")")):
        p_idx = s.find(open_p)
        if p_idx >= 3 and (p_idx <= max_len or close_p not in s[p_idx + 1:]):
            s = s[:p_idx].strip(" \t。；;，,、：:？?")
            break
    if display_width(s) <= max_len:
        return s
    if re.search(r"[A-Za-z]{3}", s):
        return clip_display(s, max_len)

    min_break = 4 if max_len > 7 else 2
    best_break = -1
    for i in range(min_break, min(len(s), max_len + 1)):
        ch = s[i]
        if ch not in _TRIM_BOUNDARY_CHARS:
            continue
        prev_bg = s[i - 1 : i + 1] if i > 0 else ""
        next_bg = s[i : i + 2]
        if prev_bg in _TRIM_BOUNDARY_SKIP_BIGRAMS or next_bg in _TRIM_BOUNDARY_SKIP_BIGRAMS:
            if prev_bg in ("以及", "并且", "或者", "和或") and i - 1 >= min_break:
                best_break = i - 1
            continue
        best_break = i
    if best_break >= min_break:
        cand = s[:best_break].strip(" \t。；;，,、：:＋+-/（(")
        if len(cand) >= min_break:
            return cand

    if max_len == 1:
        return s[:1]
    cut = max_len - 1
    while cut >= 3 and s[cut - 1 : cut + 1] in _TRIM_COMMON_BIGRAMS:
        cut -= 1
    head = s[:cut].rstrip(" \t。；;，,、：:＋+-/（(")
    while len(head) > 3 and head[-1] in _TRIM_TRAILING_FRAGMENTS:
        head = head[:-1].rstrip(" \t。；;，,、：:＋+-/（(")
    if not head:
        head = s[: max(1, max_len - 1)].rstrip()
    return head + "…"


def _extract_semantic_title(text: str, kind_hint: str = "") -> str:
    """确定性动宾短语提取器：把陈述句精炼为 6~14 字语义短标题，杜绝机械序号、冗余前缀与半截残词。"""
    cleaned = strip_coding_noise(_clean_text(text)).strip(" \t\r\n。；;，,、")
    if not cleaned:
        return {
            "precondition": "前置条件核验",
            "invariant": "契约守恒收口",
            "gate": "分叉条件校验",
            "entry": "接收变更输入",
            "legacy": "阻断旧路径违例",
        }.get(kind_hint, "核心状态校验")

    m_fork = _SEMANTIC_FORK_RE.search(cleaned)
    if m_fork:
        core = m_fork.group(1).strip(" \t。；;，,")
        return _compact_node_phrase(core, max_chars=12, is_question=False)

    m_switch = _SEMANTIC_SWITCH_RE.search(cleaned)
    if m_switch:
        core = m_switch.group(1).strip(" \t。；;，,")
        return _compact_node_phrase(core, max_chars=12, is_question=False)

    m_tr = _SEMANTIC_TRANSITION_RE.search(cleaned)
    if m_tr:
        core = m_tr.group(1).strip(" \t。；;，,")
        return _compact_node_phrase(core, max_chars=12, is_question=False)

    m_colon = _SEMANTIC_COLON_SPLIT_RE.match(cleaned)
    if m_colon:
        head = m_colon.group(1).strip(" \t")
        if 2 <= len(head) <= 16 and not _MECHANICAL_TITLE_RE.match(head):
            return _smart_trim_zh(head, 14)

    clauses = [c.strip(" \t") for c in re.split(r"[，；。、;]+", cleaned) if c.strip(" \t")]
    phrase = clauses[0] if clauses else cleaned
    for _ in range(3):
        nxt = _SEMANTIC_LEAD_FILLER_RE.sub("", phrase).strip()
        if nxt == phrase:
            break
        phrase = nxt
    phrase = re.sub(r"^(?:视图|服务|模块|本地)?实例(?:完成初始化并)?", "", phrase)
    phrase = re.sub(r"^计划契约中", "", phrase)
    phrase = re.sub(r"^主视口(?:自上而下)?", "", phrase)
    phrase = re.sub(r"^写入请求直接提交至", "直写", phrase)
    phrase = re.sub(r"直接读取", "直读", phrase)
    phrase = re.sub(r"最新提交状态", "最新状态", phrase)
    phrase = re.sub(r"唯一归属", "归属", phrase)
    phrase = phrase.strip(" \t。；;，,、：:")

    if len(phrase) < 4 and len(clauses) > 1:
        merged = f"{phrase}{clauses[1]}"
        phrase = merged.strip(" \t。；;，,、：:")
    phrase = _smart_trim_zh(phrase, 14)
    if not phrase or _MECHANICAL_TITLE_RE.match(phrase):
        return {
            "precondition": "前置条件核验",
            "invariant": "契约守恒收口",
            "gate": "分叉条件校验",
            "entry": "接收变更输入",
            "legacy": "阻断旧路径违例",
        }.get(kind_hint, "核心状态校验")
    return phrase


def _clamp_label(text: str, limit: int, fallback: str) -> str:
    cleaned = strip_coding_noise(_clean_text(text)).strip(" \t\r\n。；;，,、：:")
    if not cleaned:
        return fallback
    return _smart_trim_zh(cleaned, limit) or fallback


def _humanize_state_label(raw_state: str, transitions: list[dict] | None = None, limit: int = 9) -> str:
    """将英文枚举状态名程序化映射为 <= 9 字中文简洁状态名。"""
    raw = str(raw_state or "").strip()
    if not raw:
        return "未知状态"
    if re.search(r"[\u4e00-\u9fff]", raw):
        return _clamp_label(raw, limit, "受控状态")
    upper = re.sub(r"[^A-Za-z0-9]+", "_", raw).strip("_").upper()
    if upper in _STATE_EXACT_ZH:
        return _STATE_EXACT_ZH[upper][:limit]
    tokens = [tok.lower() for tok in upper.split("_") if tok]
    zh_parts: list[str] = []
    for tok in tokens:
        mapped = _STATE_TOKEN_ZH.get(tok)
        if mapped:
            zh_parts.append(mapped)
        elif mapped is None and tok.isalpha() and len(tok) <= 6:
            zh_parts.append(tok.capitalize())
    joined = "".join(zh_parts)
    if joined:
        if not joined.endswith("态") and len(joined) < limit:
            joined += "态"
        return joined[:limit]
    if transitions:
        for tr in transitions:
            if not isinstance(tr, dict):
                continue
            if str(tr.get("to_state") or "").strip() == raw:
                ev = _extract_semantic_title(
                    _sanitize_projected_mechanism_text(str(tr.get("event") or "")),
                    kind_hint="mechanic",
                )
                if ev:
                    return (ev[: max(1, limit - 1)] + "态")[:limit]
    if re.fullmatch(r"[A-Z0-9_]+", raw):
        return "受控状态"
    return _clamp_label(raw, limit, "受控状态")


def _infer_sm_node_type(raw_state: str, is_initial: bool, has_outgoing: bool) -> str:
    low = str(raw_state or "").lower()
    if is_initial:
        return "start"
    if any(k in low for k in ("fail", "err", "reject", "cancel", "expire", "abort", "drift", "stale", "block", "异常", "拒绝", "失败")):
        return "failure"
    if any(k in low for k in ("wait", "pause", "hold", "pending", "unsigned", "ready", "待签", "等待")):
        return "waiting"
    if any(k in low for k in ("review", "check", "decide", "audit", "gate", "verify", "validat", "校验")):
        return "decision"
    if not has_outgoing or any(k in low for k in ("done", "complete", "success", "signed", "locked", "ok", "closed", "resolved", "committed", "完成", "锁定")):
        return "success"
    return "active"


def _build_algorithm_steps(preconditions: str, core_mechanics: list[str], invariants: str) -> list[dict]:
    pre_raw = _ROLE_PREFIX_RE.sub("", _extract_semantic_title(preconditions, "precondition")).strip()
    inv_raw = _ROLE_PREFIX_RE.sub("", _extract_semantic_title(invariants, "invariant")).strip()
    pre_core = _smart_trim_zh(pre_raw, 11)
    inv_core = _smart_trim_zh(inv_raw, 11)
    pre_lbl = f"前提：{pre_core}" if pre_core else "前提：前置条件核验"
    inv_lbl = f"守恒：{inv_core}" if inv_core else "守恒：契约守恒收口"
    steps: list[dict] = [{"label": pre_lbl, "detail": preconditions}]
    used_labels: set[str] = {pre_lbl, inv_lbl}
    suffix_pool = ("校验", "约束", "同步", "收口")
    for mech in core_mechanics:
        lbl = _extract_semantic_title(mech, kind_hint="mechanic")
        if lbl in used_labels:
            clauses = [c.strip(" \t") for c in re.split(r"[，；。、;]+", strip_coding_noise(_clean_text(mech))) if c.strip(" \t")]
            for cl in clauses[1:]:
                cand = _extract_semantic_title(cl, kind_hint="mechanic")
                if cand and cand not in used_labels:
                    lbl = cand
                    break
        if lbl in used_labels:
            for suf in suffix_pool:
                base = _smart_trim_zh(lbl, max(1, 14 - len(suf))).rstrip("…")
                cand = base + suf
                if cand not in used_labels:
                    lbl = cand
                    break
        used_labels.add(lbl)
        steps.append({"label": lbl, "detail": mech})
    steps.append({"label": inv_lbl, "detail": invariants})
    return steps


def _build_decision_flow_graph_model(
    alg: dict,
    seq: dict | None,
    source_ptr: str,
) -> dict:
    """编译面向 decision_flow 双泳道判定分叉图的同源结构化图模型。"""
    fork = seq.get("fork") if isinstance(seq, dict) and isinstance(seq.get("fork"), dict) else {}
    prefix_list = seq.get("shared_prefix") if isinstance(seq, dict) and isinstance(seq.get("shared_prefix"), list) else []
    suffix_list = seq.get("shared_suffix") if isinstance(seq, dict) and isinstance(seq.get("shared_suffix"), list) else []
    branch_after = fork.get("branch_after") if isinstance(fork.get("branch_after"), list) else []
    branch_before = fork.get("branch_before") if isinstance(fork.get("branch_before"), list) else []

    pre_src = _sanitize_projected_mechanism_text(str(alg.get("preconditions") or "").strip())
    prefix_act = (
        _sanitize_projected_mechanism_text(_clean_text(prefix_list[0].get("action")))
        if prefix_list and isinstance(prefix_list[0], dict)
        else ""
    )
    if prefix_act:
        entry_raw = prefix_act
        entry_ptr = f"{source_ptr}.shared_prefix[0]"
    else:
        entry_raw = pre_src
        entry_ptr = f"{source_ptr}.preconditions"
    entry_obj = prefix_list[0] if prefix_act else None
    entry_label = _node_label(entry_obj, "label", entry_raw, 8) or "接收变更输入"

    div_raw = _sanitize_projected_mechanism_text(_clean_text(fork.get("divergence_point")))
    title_clean = _sanitize_projected_mechanism_text(str(alg.get("title") or ""))
    mechs = [
        cleaned_m
        for m in (alg.get("core_mechanics") or [])
        for cleaned_m in (_sanitize_projected_mechanism_text(str(m).strip()),)
        if cleaned_m
    ]
    if div_raw:
        gate_base = div_raw
        gate_ptr = f"{source_ptr}.fork.divergence_point"
    else:
        gate_base = mechs[0] if mechs else title_clean
        gate_ptr = f"{source_ptr}.core_mechanics[0]"
    gate_label = _node_label(fork if div_raw else None, "divergence_label", gate_base, 8, is_question=True)
    gate_core = gate_label.rstrip("？?")

    action_sources: list[tuple[str, str, str, dict | None]] = []
    if branch_after:
        for idx, b_step in enumerate(branch_after[:2]):
            if isinstance(b_step, dict):
                act = _sanitize_projected_mechanism_text(_clean_text(b_step.get("action")))
                if act:
                    note = _sanitize_projected_mechanism_text(_clean_text(b_step.get("note"))) or act
                    action_sources.append((act, f"{source_ptr}.fork.branch_after[{idx}]", note, b_step))
    if not action_sources and mechs:
        non_fork_mechs = [
            (idx, m_txt)
            for idx, m_txt in enumerate(mechs)
            if not m_txt.startswith("围绕关键分叉点")
        ]
        chosen_mechs = non_fork_mechs[:2] if non_fork_mechs else list(enumerate(mechs[:2]))
        for idx, m_txt in chosen_mechs:
            action_sources.append((m_txt, f"{source_ptr}.core_mechanics[{idx}]", m_txt, None))
    if not action_sources:
        action_sources.append(("执行新路径核心裁决", f"{source_ptr}.core_mechanics[0]", title_clean, None))

    new_actions: list[dict] = []
    for idx, (act_txt, act_ptr, act_detail, act_obj) in enumerate(action_sources[:2]):
        new_actions.append({
            "id": f"new_act_{idx + 1}",
            "label": _node_label(act_obj, "label", act_txt, 8) or "执行新主路径",
            "detail": _clip_brief_text(act_detail, 90),
            "change": "added",
            "source_ptr": act_ptr,
        })

    inv_raw = _sanitize_projected_mechanism_text(str(alg.get("invariants") or "").strip())
    merge_raw = _sanitize_projected_mechanism_text(_clean_text(fork.get("merge_point")))
    suffix_raw = (
        _sanitize_projected_mechanism_text(_clean_text(suffix_list[0].get("action")))
        if suffix_list and isinstance(suffix_list[0], dict)
        else ""
    )
    goal_src = merge_raw or suffix_raw or inv_raw
    goal_obj, goal_key = (fork, "merge_label") if merge_raw else ((suffix_list[0], "label") if suffix_raw else (None, "label"))
    goal_ptr = f"{source_ptr}.fork.merge_point" if merge_raw else (f"{source_ptr}.shared_suffix[0]" if suffix_raw else f"{source_ptr}.invariants")
    invariant_goal = {
        "id": "invariant_goal",
        "label": _node_label(goal_obj, goal_key, goal_src, 8) or "契约守恒收口",
        "detail": _clip_brief_text(inv_raw or goal_src, 90),
        "change": "modified",
        "source_ptr": goal_ptr,
    }

    guard_before_clean = _sanitize_projected_mechanism_text(_clean_text(fork.get("guard_before")))
    if branch_before and isinstance(branch_before[0], dict):
        b_act = _sanitize_projected_mechanism_text(_clean_text(branch_before[0].get("action")))
        b_note = _sanitize_projected_mechanism_text(_clean_text(branch_before[0].get("note")))
        legacy_act = b_act or guard_before_clean or "阻断违例与双源失步"
        legacy_note = b_note or guard_before_clean or "旧路径失步风险"
        legacy_ptr = f"{source_ptr}.fork.branch_before[0]"
        legacy_obj = branch_before[0] if b_act else None
    else:
        legacy_obj = None
        legacy_act = guard_before_clean or "阻断违例与双源失步"
        legacy_note = guard_before_clean or "旧路径失步风险"
        legacy_ptr = f"{source_ptr}.fork.guard_before" if fork.get("guard_before") else source_ptr

    blocked_legacy = {
        "id": "blocked_legacy",
        "label": _node_label(legacy_obj, "label", legacy_act, 8) or "阻断旧路径",
        "sublabel": _compact_node_phrase(legacy_note, max_chars=7, is_question=False) or "旧路径风险",
        "detail": _clip_brief_text(legacy_note, 90),
        "change": "removed",
        "source_ptr": legacy_ptr,
    }

    edges: list[dict] = [
        {"id": "edge_entry_gate", "from": "entry", "to": "decision_gate", "label": "", "variant": "default"},
        {"id": "edge_gate_new", "from": "decision_gate", "to": new_actions[0]["id"], "label": "新路径", "variant": "emphasis"},
    ]
    if len(new_actions) == 2:
        edges.append({"id": "edge_act_chain", "from": new_actions[0]["id"], "to": new_actions[1]["id"], "label": "", "variant": "emphasis"})
        edges.append({"id": "edge_act_goal", "from": new_actions[1]["id"], "to": "invariant_goal", "label": "", "variant": "emphasis"})
    else:
        edges.append({"id": "edge_act_goal", "from": new_actions[0]["id"], "to": "invariant_goal", "label": "", "variant": "emphasis"})
    edges.append({"id": "edge_gate_old", "from": "decision_gate", "to": "blocked_legacy", "label": "旧路径", "variant": "dashed"})

    step_count = len(alg.get("steps") or []) or (len(mechs) + 2)
    step_targets: list[dict] = []
    for s_idx in range(step_count):
        if s_idx == 0:
            step_targets.append({"node_id": "entry", "edge_id": "edge_entry_gate", "source_ptr": entry_ptr})
        elif s_idx == step_count - 1:
            step_targets.append({"node_id": "invariant_goal", "edge_id": "edge_act_goal", "source_ptr": goal_ptr})
        elif s_idx == 1:
            step_targets.append({"node_id": new_actions[0]["id"], "edge_id": "edge_gate_new", "source_ptr": new_actions[0]["source_ptr"]})
        elif s_idx == 2 and len(new_actions) == 2:
            step_targets.append({"node_id": new_actions[1]["id"], "edge_id": "edge_act_chain", "source_ptr": new_actions[1]["source_ptr"]})
        else:
            step_targets.append({"node_id": "decision_gate", "edge_id": "edge_gate_old", "source_ptr": gate_ptr})

    return {
        "kind": "decision_flow",
        "source_ptr": source_ptr,
        "lanes": [
            {"id": "lane_new", "label": "新机制主路径"},
            {"id": "lane_old", "label": "旧路径阻断"},
        ],
        "entry": {
            "id": "entry",
            "label": entry_label,
            "detail": _clip_brief_text(pre_src or entry_raw, 90),
            "source_ptr": entry_ptr,
        },
        "decision_gate": {
            "id": "decision_gate",
            "label": gate_label,
            "detail": _clip_brief_text(div_raw or gate_core, 90),
            "source_ptr": gate_ptr,
        },
        "new_actions": new_actions,
        "invariant_goal": invariant_goal,
        "blocked_legacy": blocked_legacy,
        "edges": edges,
        "step_targets": step_targets,
    }


def _build_state_lifecycle_graph_model(
    alg: dict,
    sm: dict,
    source_ptr: str,
) -> dict:
    """编译面向 Archify v3 lifecycle 状态转移图的同源结构化图模型（<=5态，mainPath 2..3态）。"""
    all_trs = [t for t in (sm.get("transitions") or []) if isinstance(t, dict)]
    active_trs = [t for t in all_trs if t.get("op") != "keep"] or all_trs
    initial_raw = str(sm.get("initial") or "").strip()

    state_order: list[str] = []
    for tr in active_trs:
        for k in ("from_state", "to_state"):
            sv = str(tr.get(k) or "").strip()
            if sv and sv not in state_order:
                state_order.append(sv)
    if initial_raw and initial_raw in state_order:
        state_order.remove(initial_raw)
        state_order.insert(0, initial_raw)
    elif not initial_raw and state_order:
        initial_raw = state_order[0]

    has_failure = any(
        _infer_sm_node_type(s, s == initial_raw, True) == "failure"
        for s in state_order
    )
    synth_fail_from = ""
    if not has_failure and len(state_order) < 5:
        for tr in active_trs:
            fp = tr.get("failure_post")
            if isinstance(fp, dict) and any(_clean_text(fp.get(k)) for k in ("disk", "memory", "retry")):
                synth_fail_from = str(tr.get("from_state") or "").strip()
                break

    if len(state_order) > 5:
        degree: dict[str, int] = {s: 0 for s in state_order}
        for tr in active_trs:
            fr, to = str(tr.get("from_state") or "").strip(), str(tr.get("to_state") or "").strip()
            if fr in degree:
                degree[fr] += 1
            if to in degree:
                degree[to] += 1
        out_set = {str(t.get("from_state") or "").strip() for t in active_trs}
        scored = sorted(
            state_order,
            key=lambda s: (
                0 if s == initial_raw else 1,
                0 if _infer_sm_node_type(s, False, s in out_set) == "failure" else 1,
                0 if s not in out_set else 1,
                -degree.get(s, 0),
                state_order.index(s),
            ),
        )
        keep_set = set(scored[:5])
        state_order = [s for s in state_order if s in keep_set]

    state_set = set(state_order)
    used_sids: set[str] = set()
    raw_to_sid: dict[str, str] = {}
    for rs in state_order:
        base_sid = safe_archify_id(f"st_{rs}")
        sid = base_sid
        idx = 2
        while sid in used_sids:
            sid = safe_archify_id(f"{base_sid}_{idx}")
            idx += 1
        used_sids.add(sid)
        raw_to_sid[rs] = sid

    out_states = {str(t.get("from_state") or "").strip() for t in active_trs if str(t.get("from_state") or "").strip() in state_set and str(t.get("to_state") or "").strip() in state_set}
    states_out: list[dict] = []
    for rs in state_order:
        sid = raw_to_sid[rs]
        states_out.append({
            "id": sid,
            "raw_state": rs,
            "label": _humanize_state_label(rs, active_trs, limit=9),
            "type": _infer_sm_node_type(rs, rs == initial_raw, rs in out_states),
            "source_ptr": f"{source_ptr}.states[{rs}]",
        })

    transitions_out: list[dict] = []
    used_tids: set[str] = set()
    adj: dict[str, list[str]] = {s["id"]: [] for s in states_out}
    sid_type = {s["id"]: s["type"] for s in states_out}
    for t_idx, tr in enumerate(active_trs):
        fr_raw = str(tr.get("from_state") or "").strip()
        to_raw = str(tr.get("to_state") or "").strip()
        if fr_raw not in raw_to_sid or to_raw not in raw_to_sid or fr_raw == to_raw:
            continue
        fr_id, to_id = raw_to_sid[fr_raw], raw_to_sid[to_raw]
        base_tid = safe_archify_id(f"tr_{tr.get('id') or f'{fr_raw}_{to_raw}'}")
        tid = base_tid
        seq_n = 2
        while tid in used_tids:
            tid = safe_archify_id(f"{base_tid}_{seq_n}")
            seq_n += 1
        used_tids.add(tid)
        op = str(tr.get("op") or "keep")
        variant = "dashed" if (op == "remove" or sid_type.get(to_id) == "failure") else ("emphasis" if op == "add" else "default")
        change = {"add": "added", "modify": "modified", "remove": "removed"}.get(op, "unchanged")
        ev_clean = _sanitize_projected_mechanism_text(_clean_text(tr.get("event") or ""))
        act_clean = _sanitize_projected_mechanism_text(_clean_text(tr.get("action") or ""))
        ev_label = _clamp_label(_extract_semantic_title(ev_clean, "mechanic"), 8, "状态迁移")
        if ev_label.startswith("状态跃迁："):
            ev_label = ev_label[5:][:8]
        fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
        detail_lines = [
            f"事件: {_clip_brief_text(ev_clean or '触发事件', 28)}",
            f"动作: {_clip_brief_text(act_clean or '执行状态转移', 36)}",
        ]
        if any(_clean_text(fp.get(k)) for k in ("disk", "memory", "retry")):
            detail_lines.append("含失败后置异常保护（明细见页尾契约附录）")
        transitions_out.append({
            "id": tid,
            "from": fr_id,
            "to": to_id,
            "label": ev_label,
            "variant": variant,
            "change": change,
            "detail": "\n".join(detail_lines),
            "source_ptr": f"{source_ptr}.transitions[{t_idx}]",
        })
        if to_id not in adj[fr_id]:
            adj[fr_id].append(to_id)

    if synth_fail_from and synth_fail_from in raw_to_sid and len(states_out) < 5:
        fail_sid = safe_archify_id("st_failure_intercept")
        states_out.append({
            "id": fail_sid,
            "raw_state": "FAILURE_INTERCEPTED",
            "label": "异常拦截态",
            "type": "failure",
            "source_ptr": source_ptr,
        })
        transitions_out.append({
            "id": safe_archify_id("tr_failure_intercept"),
            "from": raw_to_sid[synth_fail_from],
            "to": fail_sid,
            "label": "异常拦截",
            "variant": "dashed",
            "change": "added",
            "detail": "失败后置守卫阻断并回滚",
            "source_ptr": source_ptr,
        })
        adj[fail_sid] = []
        sid_type[fail_sid] = "failure"

    # 主干严格控制 2..3 态，保障 Archify lifecycle SVG readableWidth <= 760px
    ordered_sids = [s["id"] for s in states_out]
    best_path: list[str] = []

    def _dfs(cur: str, path: list[str], seen: set[str]):
        nonlocal best_path
        if len(path) > len(best_path):
            best_path = list(path)
        if len(path) >= 3:
            return
        for nxt in adj.get(cur, ()):
            if nxt in seen or sid_type.get(nxt) == "failure":
                continue
            seen.add(nxt)
            path.append(nxt)
            _dfs(nxt, path, seen)
            path.pop()
            seen.remove(nxt)

    non_fail_starts = [s for s in ordered_sids if sid_type.get(s) != "failure"]
    for st_cand in non_fail_starts[:2]:
        _dfs(st_cand, [st_cand], {st_cand})
        if len(best_path) >= 3:
            break
    if len(best_path) < 2 and len(ordered_sids) >= 2:
        best_path = ordered_sids[:2]

    step_count = len(alg.get("steps") or []) or 3
    step_targets: list[dict] = []
    for s_idx in range(step_count):
        if s_idx == 0 and transitions_out:
            step_targets.append({
                "node_id": transitions_out[0]["from"],
                "edge_id": transitions_out[0]["id"],
                "source_ptr": transitions_out[0]["source_ptr"],
            })
        elif s_idx == step_count - 1 and best_path:
            end_sid = best_path[-1]
            in_tr = next((t for t in transitions_out if t["to"] == end_sid), transitions_out[-1] if transitions_out else None)
            step_targets.append({
                "node_id": end_sid,
                "edge_id": in_tr["id"] if in_tr else "",
                "source_ptr": f"{source_ptr}.invariants",
            })
        elif transitions_out:
            tr_pick = transitions_out[min(s_idx - 1, len(transitions_out) - 1)]
            step_targets.append({
                "node_id": tr_pick["to"],
                "edge_id": tr_pick["id"],
                "source_ptr": tr_pick["source_ptr"],
            })
        else:
            fallback_sid = ordered_sids[0] if ordered_sids else ""
            step_targets.append({"node_id": fallback_sid, "edge_id": "", "source_ptr": source_ptr})

    return {
        "kind": "state_lifecycle",
        "source_ptr": source_ptr,
        "main_path": best_path[:3],
        "states": states_out,
        "transitions": transitions_out,
        "step_targets": step_targets,
    }


def _build_arch_subgraph_and_topo_walkthrough(
    norm: dict,
    ca_comps: list[dict],
) -> tuple[list[str], int, list[str], list[dict]]:
    """Pass 1: 子图诱导约简（<=5 节点）+ Kahn 拓扑排序因果导览。"""
    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    all_mods = [m for m in (arch.get("modules") or []) if isinstance(m, dict) and _is_nonempty_str(m.get("id"))]
    mod_by_id = {str(m["id"]): m for m in all_mods}
    edges = [e for e in (arch.get("edges") or []) if isinstance(e, dict)]
    state_ownership = [s for s in (arch.get("state_ownership") or []) if isinstance(s, dict)]

    # 种子集 V_delta
    seed_set: set[str] = set()
    for mod in all_mods:
        mid = str(mod["id"])
        if mod.get("op", "keep") != "keep":
            seed_set.add(mid)
            continue
        for port in mod.get("ports") or []:
            if isinstance(port, dict) and (port.get("op", "keep") != "keep" or bool(port.get("breaking"))):
                seed_set.add(mid)
                break
    for st in state_ownership:
        if st.get("op", "keep") != "keep":
            owner = str(st.get("owner_module") or "").strip()
            if owner and owner in mod_by_id:
                seed_set.add(owner)
    changed_edges = [e for e in edges if e.get("op", "keep") != "keep"]
    for edge in changed_edges:
        for end_key in ("from", "to"):
            end_id = str(edge.get(end_key) or "").strip()
            if end_id and end_id in mod_by_id:
                seed_set.add(end_id)

    selected: list[str] = []
    for c in ca_comps:
        cid = str(c.get("id") or "").strip()
        if cid and cid in mod_by_id and cid not in selected:
            selected.append(cid)
            if len(selected) >= 5:
                break
    for mod in all_mods:
        mid = str(mod["id"])
        if mid in seed_set and mid not in selected:
            selected.append(mid)
            if len(selected) >= 5:
                break
    if not selected:
        for mod in all_mods[:3]:
            selected.append(str(mod["id"]))

    # 仅补充与非 keep 边直接相连的至多 2 个 1-hop 上下文邻居，总数 <= 5
    neighbor_added = 0
    selected_set = set(selected)
    for edge in changed_edges:
        if neighbor_added >= 2 or len(selected) >= 5:
            break
        fr = str(edge.get("from") or "").strip()
        to = str(edge.get("to") or "").strip()
        if fr in selected_set or to in selected_set:
            for cand in (to, fr):
                if cand and cand in mod_by_id and cand not in selected_set:
                    selected.append(cand)
                    selected_set.add(cand)
                    neighbor_added += 1
                    if neighbor_added >= 2 or len(selected) >= 5:
                        break

    pruned_keep_count = sum(
        1
        for m in all_mods
        if str(m["id"]) not in selected_set and str(m.get("op") or "keep") == "keep"
    )

    # Kahn 拓扑排序：上游被调用契约（to）与 authority 状态所有者优先，下游调用/派生投影在后
    auth_owners = {
        str(s.get("owner_module") or "").strip()
        for s in state_ownership
        if str(s.get("kind") or "") == "authority" and str(s.get("owner_module") or "").strip() in selected_set
    }
    topo_adj: dict[str, set[str]] = {mid: set() for mid in selected}
    indeg: dict[str, int] = {mid: 0 for mid in selected}
    for edge in edges:
        fr = str(edge.get("from") or "").strip()
        to = str(edge.get("to") or "").strip()
        if fr in selected_set and to in selected_set and fr != to:
            if fr not in topo_adj[to]:
                topo_adj[to].add(fr)
                indeg[fr] += 1

    def _prio(mid: str) -> tuple[int, int, str]:
        mod = mod_by_id.get(mid) or {}
        return (
            0 if mid in auth_owners else 1,
            0 if str(mod.get("op") or "keep") != "keep" else 1,
            mid,
        )

    remaining = set(selected)
    topo_order: list[str] = []
    while remaining:
        zeros = sorted([m for m in remaining if indeg[m] == 0], key=_prio)
        pick = zeros[0] if zeros else sorted(remaining, key=_prio)[0]
        remaining.remove(pick)
        topo_order.append(pick)
        for nxt in topo_adj[pick]:
            if nxt in remaining:
                indeg[nxt] = max(0, indeg[nxt] - 1)

    changed_walk_ids = [
        mid for mid in topo_order
        if str((mod_by_id.get(mid) or {}).get("op") or "keep") != "keep"
    ]
    selected_changed_edges = [
        e for e in changed_edges
        if str(e.get("from") or "") in selected_set and str(e.get("to") or "") in selected_set
    ]
    walk_steps: list[dict] = []
    if changed_walk_ids:
        for mid in changed_walk_ids[:4]:
            mod = mod_by_id[mid]
            role_clean = strip_coding_noise(_clean_text(mod.get("role"))) or mid
            op_val = str(mod.get("op") or "keep")
            op_zh = _OP_LABELS.get(op_val, "调整")
            short_role = str(mod.get("label") or "").strip() or _extract_semantic_title(role_clean, "mechanic")
            walk_steps.append({
                "title": _clip_brief_text(f"{op_zh}{short_role}", 40),
                "explanation": _clip_brief_text(f"该节点{op_zh}职责：{role_clean}。", 200),
                "focus_id": mid,
                "source_ptr": f"architecture.modules[{mid}]",
            })
        if len(walk_steps) < 2 and selected_changed_edges:
            for edge in selected_changed_edges:
                if len(walk_steps) >= 4:
                    break
                fr = str(edge.get("from") or "").strip()
                to = str(edge.get("to") or "").strip()
                focus_id = fr if fr in changed_walk_ids else (to if to in changed_walk_ids else fr)
                op_val = str(edge.get("op") or "modify")
                op_zh = _OP_LABELS.get(op_val, "调整")
                to_role = strip_coding_noise(_clean_text((mod_by_id.get(to) or {}).get("role"))) or to
                fr_role = strip_coding_noise(_clean_text((mod_by_id.get(fr) or {}).get("role"))) or fr
                edge_note = strip_coding_noise(_clean_text(edge.get("reason") or edge.get("contract") or ""))
                to_short = _extract_semantic_title(to_role, "mechanic")
                fr_short = _extract_semantic_title(fr_role, "mechanic")
                walk_steps.append({
                    "title": _clip_brief_text(f"{op_zh}依赖：{to_short}", 40),
                    "explanation": _clip_brief_text(
                        edge_note or f"{fr_short}到{to_short}的契约关系{op_zh}。",
                        200,
                    ),
                    "focus_id": focus_id,
                    "source_ptr": f"architecture.edges[{fr}->{to}]",
                })
    else:
        for mid in topo_order[:4]:
            mod = mod_by_id[mid]
            role_clean = strip_coding_noise(_clean_text(mod.get("role"))) or mid
            op_val = str(mod.get("op") or "keep")
            op_zh = _OP_LABELS.get(op_val, "保留")
            short_role = str(mod.get("label") or "").strip() or _extract_semantic_title(role_clean, "mechanic")
            walk_steps.append({
                "title": _clip_brief_text(f"{op_zh}{short_role}", 40),
                "explanation": _clip_brief_text(f"该节点{op_zh}职责：{role_clean}。", 200),
                "focus_id": mid,
                "source_ptr": f"architecture.modules[{mid}]",
            })

    if not walk_steps and topo_order:
        mid = topo_order[0]
        walk_steps.append({
            "title": "校验状态主权与依赖边界",
            "explanation": "围绕核心变更节点校验职责与契约闭合。",
            "focus_id": mid,
            "source_ptr": f"architecture.modules[{mid}]",
        })
    if len(walk_steps) < 2 and topo_order:
        anchor = topo_order[-1]
        walk_steps.append({
            "title": "收拢未变更底座兼容性",
            "explanation": (
                f"其余 {pruned_keep_count} 个底座模块保持不变。"
                if pruned_keep_count > 0
                else "未涉及变更的底座模块维持既有职责不变。"
            ),
            "focus_id": anchor,
            "source_ptr": f"architecture.modules[{anchor}]",
        })
    elif pruned_keep_count > 0 and walk_steps:
        tail_exp = walk_steps[-1]["explanation"]
        if "保持不变" not in tail_exp:
            walk_steps[-1]["explanation"] = _clip_brief_text(
                f"{tail_exp} 其余 {pruned_keep_count} 个底座模块保持不变。",
                200,
            )

    return selected, pruned_keep_count, topo_order, walk_steps[:4]


def _purify_sequence_mechanism(seq: dict, unit_id: str, seq_idx: int = 0) -> dict:
    seq_id = str(seq.get("id") or "")
    title = (
        _clip_brief_text(_sanitize_projected_mechanism_text(_clean_text(seq.get("title"))), 60)
        or "核心控制流分叉"
    )
    prefix_parts = [
        _sanitize_projected_mechanism_text(_clean_text(p.get("action")))
        for p in (seq.get("shared_prefix") or [])
        if isinstance(p, dict)
    ]
    prefix_parts = [p for p in prefix_parts if p]
    pre = "；".join(prefix_parts) if prefix_parts else f"触发流程「{title}」"
    fork = seq.get("fork") if isinstance(seq.get("fork"), dict) else {}
    div_pt = _sanitize_projected_mechanism_text(_clean_text(fork.get("divergence_point")))
    g_before = _sanitize_projected_mechanism_text(_clean_text(fork.get("guard_before")))
    g_after = _sanitize_projected_mechanism_text(_clean_text(fork.get("guard_after")))
    mechs: list[str] = []
    if div_pt:
        mechs.append(f"围绕关键分叉点「{div_pt}」隔离新旧路径")
    if g_before or g_after:
        mechs.append(f"由「{g_before or '既有分支'}」切换为「{g_after or '新分支'}」")
    for step in fork.get("branch_after") or []:
        if len(mechs) >= 4:
            break
        if isinstance(step, dict):
            action = _sanitize_projected_mechanism_text(_clean_text(step.get("action")))
            if action:
                mechs.append(action)
    if not mechs:
        mechs.append(f"按新设计执行「{title}」核心控制流")
    suffix_parts = [
        _sanitize_projected_mechanism_text(_clean_text(s.get("action")))
        for s in (seq.get("shared_suffix") or [])
        if isinstance(s, dict)
    ]
    suffix_parts = [s for s in suffix_parts if s]
    eq_raw = _clean_text(fork.get("equivalence"))
    eq_zh = _EQUIV_LABELS.get(eq_raw, _sanitize_projected_mechanism_text(eq_raw)) if eq_raw else ""
    inv_parts = []
    if suffix_parts:
        inv_parts.append("；".join(suffix_parts))
    if eq_zh:
        inv_parts.append(eq_zh)
    inv = "；".join(inv_parts) if inv_parts else "收口保持结果语义确定与边界闭合"
    pre = _clip_brief_text(pre, 220)
    mechs = [_clip_brief_text(m, 220) for m in mechs[:4]]
    inv = _clip_brief_text(inv, 240)
    steps = _build_algorithm_steps(pre, mechs, inv)
    out = {
        "id": seq_id or "SEQ-CORE",
        "unit_id": unit_id,
        "diagram_ref": seq_id,
        "diagram_kind": "sequence",
        "title": title,
        "preconditions": pre,
        "core_mechanics": mechs,
        "invariants": inv,
        "steps": steps,
        "leaves": [str(x) for x in (seq.get("leaves") or []) if _is_nonempty_str(x)],
    }
    out["graph_model"] = _build_decision_flow_graph_model(out, seq, f"core_logic.sequences[{seq_idx}]")
    return out


def _purify_state_machine_mechanism(sm: dict, unit_id: str, sm_idx: int = 0) -> dict:
    sm_id = str(sm.get("id") or "")
    title = (
        _clip_brief_text(_sanitize_projected_mechanism_text(_clean_text(sm.get("title"))), 60)
        or "状态转移与异常恢复"
    )
    all_trs = [t for t in (sm.get("transitions") or []) if isinstance(t, dict)]
    active_trs = [t for t in all_trs if t.get("op") != "keep"] or all_trs
    if active_trs:
        first = active_trs[0]
        f_state = _humanize_state_label(str(first.get("from_state") or ""), active_trs, limit=9)
        f_event = _sanitize_projected_mechanism_text(_clean_text(first.get("event"))) or "关键事件"
        f_guard = _sanitize_projected_mechanism_text(_clean_text(first.get("guard")))
        guard_clause = f"且满足「{f_guard}」" if f_guard else ""
        pre = f"处于「{f_state}」并收到「{f_event}」{guard_clause}"
    else:
        pre = f"进入状态机「{title}」受控生命周期"
    mechs: list[str] = []
    tr_leaves: list[str] = []
    seen_leaves: set[str] = set()
    for tr in active_trs:
        for lf in tr.get("leaves") or []:
            if _is_nonempty_str(lf) and lf not in seen_leaves:
                seen_leaves.add(lf)
                tr_leaves.append(str(lf))
        if len(mechs) >= 4:
            continue
        f_state = _humanize_state_label(str(tr.get("from_state") or ""), active_trs, limit=9)
        t_state = _humanize_state_label(str(tr.get("to_state") or ""), active_trs, limit=9)
        ev = _sanitize_projected_mechanism_text(_clean_text(tr.get("event"))) or "触发事件"
        action = _sanitize_projected_mechanism_text(_clean_text(tr.get("action"))) or "执行状态转移"
        fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
        if any(_clean_text(fp.get(k)) for k in ("disk", "memory", "retry")):
            fp_clause = "；失败时触发异常保护并保持可恢复（明细见页尾契约附录）"
        else:
            fp_clause = ""
        mechs.append(f"由 {f_state} 经「{ev}」迁至 {t_state}：{action}{fp_clause}")
    if not mechs:
        mechs.append(f"维持状态机「{title}」合法转移与失败后置保障")
    inv_items = [
        _sanitize_projected_mechanism_text(_clean_text(inv_s))
        for inv_s in (sm.get("invariants") or [])
        if _clean_text(inv_s)
    ]
    inv_items = [x for x in inv_items if x]
    inv = "；".join(inv_items) if inv_items else "异常路径保持状态一致、零脏残留且支持安全重试"
    pre = _clip_brief_text(pre, 220)
    mechs = [_clip_brief_text(m, 220) for m in mechs[:4]]
    inv = _clip_brief_text(inv, 240)
    steps = _build_algorithm_steps(pre, mechs, inv)
    out = {
        "id": sm_id or "SM-CORE",
        "unit_id": unit_id,
        "diagram_ref": sm_id,
        "diagram_kind": "state_machine",
        "title": title,
        "preconditions": pre,
        "core_mechanics": mechs,
        "invariants": inv,
        "steps": steps,
        "leaves": tr_leaves,
    }
    out["graph_model"] = _build_state_lifecycle_graph_model(out, sm, f"core_logic.state_machines[{sm_idx}]")
    return out


def _synthesize_tradeoffs_from_adrs(adrs: list[dict], fallback_goal: str) -> list[dict]:
    items: list[dict] = []
    for idx, adr in enumerate(adrs):
        adr_id = str(adr.get("id") or f"ADR-{idx + 1}")
        rej_parts = []
        for alt in adr.get("rejected_alternatives") or []:
            if not isinstance(alt, dict):
                continue
            opt = strip_coding_noise(_clean_text(alt.get("option")))
            rsn = strip_coding_noise(_clean_text(alt.get("reason")))
            if opt and rsn:
                rej_parts.append(f"{opt}（{rsn}）")
            elif opt or rsn:
                rej_parts.append(opt or rsn)
        items.append({
            "adr_id": adr_id,
            "unit_id": f"unit:adr:{adr_id}",
            "high_risk": bool(adr.get("high_risk")),
            "topic": strip_coding_noise(_clean_text(adr.get("title"))) or f"关键决策 {adr_id}",
            "chosen": strip_coding_noise(_clean_text(adr.get("decision"))) or "采纳既定方案",
            "rejected": strip_coding_noise("；".join(rej_parts)) if rej_parts else "未声明显式否定方案",
            "impact": strip_coding_noise(_clean_text(adr.get("tradeoff"))) or "按决策边界承担相应迁移成本",
        })
    if not items:
        items.append({
            "adr_id": "ADR-AUTO",
            "unit_id": "unit:adr:ADR-AUTO",
            "high_risk": False,
            "topic": "延续既有核心契约边界",
            "chosen": strip_coding_noise(fallback_goal) or "按计划目标推进",
            "rejected": "未声明额外备选方案",
            "impact": "影响限定在已声明模块变更范围内",
        })
    return items


def build_executive_brief_projection(plan: dict) -> dict:
    """构建面向四幕高层审阅台的纯净简报投影，显式简报直投、历史计划自动去噪合成。"""
    norm = normalize_plan(plan)
    core_suite_posture = _format_core_suite_posture(norm, resolve_effective_core_suite(norm))
    adrs = [a for a in (norm.get("adrs") or []) if isinstance(a, dict)]
    adr_risk = {str(a.get("id") or ""): bool(a.get("high_risk")) for a in adrs}
    core_logic = norm.get("core_logic") if isinstance(norm.get("core_logic"), dict) else {}
    sequences = [s for s in (core_logic.get("sequences") or []) if isinstance(s, dict)]
    state_machines = [s for s in (core_logic.get("state_machines") or []) if isinstance(s, dict)]
    seq_by_id = {str(s["id"]): (i, s) for i, s in enumerate(sequences) if _is_nonempty_str(s.get("id"))}
    sm_by_id = {str(s["id"]): (i, s) for i, s in enumerate(state_machines) if _is_nonempty_str(s.get("id"))}
    active_sm_ids = {
        str(s["id"])
        for s in state_machines
        if _is_nonempty_str(s.get("id"))
        and any(isinstance(t, dict) and t.get("op") != "keep" for t in (s.get("transitions") or []))
    }

    brief = norm.get("design_brief")
    if isinstance(brief, dict):
        bg_raw = brief.get("background_and_goals") if isinstance(brief.get("background_and_goals"), dict) else {}
        ca_raw = brief.get("conceptual_architecture") if isinstance(brief.get("conceptual_architecture"), dict) else {}
        ca_comps_raw = copy.deepcopy(ca_raw.get("components") or [])
        selected_ids, pruned_keep_count, topo_order, _topo_walk = _build_arch_subgraph_and_topo_walkthrough(
            norm,
            ca_comps_raw,
        )
        background_and_goals = {
            "pain_point": str(bg_raw.get("pain_point") or ""),
            "goal": str(bg_raw.get("goal") or ""),
            "scope_boundary": str(bg_raw.get("scope_boundary") or ""),
        }
        walk_out = []
        for w_item in copy.deepcopy(ca_raw.get("walkthrough") or []):
            if isinstance(w_item, dict):
                fid = str(w_item.get("focus_id") or "").strip()
                w_item.setdefault("source_ptr", f"architecture.modules[{fid}]" if fid else "design_brief.conceptual_architecture.walkthrough")
            walk_out.append(w_item)
        conceptual_architecture = {
            "overview": str(ca_raw.get("overview") or ""),
            "components": ca_comps_raw,
            "walkthrough": walk_out,
            "selected_module_ids": selected_ids,
            "pruned_keep_count": pruned_keep_count,
            "topo_order": topo_order,
        }
        core_algorithms: list[dict] = []
        referenced_diagrams: set[str] = set()
        for alg_idx, alg in enumerate(brief.get("core_algorithms") or []):
            if not isinstance(alg, dict):
                continue
            alg_id = str(alg.get("id") or f"alg-{alg_idx}")
            dref = _clean_text(alg.get("diagram_ref"))
            pre = str(alg.get("preconditions") or "")
            mechs = [str(m) for m in (alg.get("core_mechanics") or []) if isinstance(m, str)]
            inv = str(alg.get("invariants") or "")
            steps = _build_algorithm_steps(pre, mechs, inv)
            alg_entry: dict = {
                "id": alg_id,
                "title": str(alg.get("title") or ""),
                "diagram_ref": dref,
                "preconditions": pre,
                "core_mechanics": mechs,
                "invariants": inv,
                "steps": steps,
                "leaves": [str(x) for x in (alg.get("leaves") or []) if _is_nonempty_str(x)],
            }
            if dref in seq_by_id:
                s_idx, seq_obj = seq_by_id[dref]
                alg_entry["unit_id"] = f"unit:sequence:{dref}"
                alg_entry["diagram_kind"] = "sequence"
                alg_entry["graph_model"] = _build_decision_flow_graph_model(alg_entry, seq_obj, f"core_logic.sequences[{s_idx}]")
                referenced_diagrams.add(dref)
            elif dref in active_sm_ids and dref in sm_by_id:
                sm_idx, sm_obj = sm_by_id[dref]
                alg_entry["unit_id"] = f"unit:state_machine:{dref}"
                alg_entry["diagram_kind"] = "state_machine"
                alg_entry["graph_model"] = _build_state_lifecycle_graph_model(alg_entry, sm_obj, f"core_logic.state_machines[{sm_idx}]")
                referenced_diagrams.add(dref)
            else:
                alg_entry["unit_id"] = f"unit:algorithm:{alg_id}"
                alg_entry["diagram_kind"] = "none"
                alg_entry["graph_model"] = _build_decision_flow_graph_model(alg_entry, None, f"design_brief.core_algorithms[{alg_idx}]")
            core_algorithms.append(alg_entry)

        raw_tradeoffs = brief.get("tradeoffs")
        if isinstance(raw_tradeoffs, list) and len(raw_tradeoffs) > 0:
            tradeoffs: list[dict] = []
            for idx, item in enumerate(raw_tradeoffs):
                if not isinstance(item, dict):
                    continue
                adr_id = str(item.get("adr_id") or f"ADR-{idx + 1}")
                tradeoffs.append({
                    "adr_id": adr_id,
                    "unit_id": f"unit:adr:{adr_id}",
                    "high_risk": bool(item.get("high_risk", adr_risk.get(adr_id, False))),
                    "topic": str(item.get("topic") or ""),
                    "chosen": str(item.get("chosen") or ""),
                    "rejected": str(item.get("rejected") or ""),
                    "impact": str(item.get("impact") or ""),
                })
        else:
            tradeoffs = _synthesize_tradeoffs_from_adrs(adrs, background_and_goals["goal"])

        supplementary_mechanisms: dict[str, dict] = {}
        for seq_id, (s_idx, seq) in seq_by_id.items():
            if seq_id not in referenced_diagrams:
                uid = f"unit:sequence:{seq_id}"
                supplementary_mechanisms[uid] = _purify_sequence_mechanism(seq, uid, seq_idx=s_idx)
        for sm_id, (sm_idx, sm) in sm_by_id.items():
            if sm_id not in referenced_diagrams and sm_id in active_sm_ids:
                uid = f"unit:state_machine:{sm_id}"
                supplementary_mechanisms[uid] = _purify_state_machine_mechanism(sm, uid, sm_idx=sm_idx)

        return {
            "source_mode": "explicit",
            "background_and_goals": background_and_goals,
            "conceptual_architecture": conceptual_architecture,
            "core_algorithms": core_algorithms,
            "tradeoffs": tradeoffs,
            "supplementary_mechanisms": supplementary_mechanisms,
            "core_suite_posture": core_suite_posture,
        }

    # purified_legacy：自动从历史字段经 strip_coding_noise + Pass 1 拓扑排序合成纯净四幕投影。
    symptom = norm.get("symptom") if isinstance(norm.get("symptom"), dict) else {}
    quote_parts = [
        strip_coding_noise(_clean_text(q.get("quote")))
        for q in (symptom.get("user_quotes") or [])
        if isinstance(q, dict)
    ]
    quote_parts = [q for q in quote_parts if q]
    why_clean = strip_coding_noise(_clean_text(norm.get("why")))
    must_no = symptom.get("must_answer_no") if isinstance(symptom.get("must_answer_no"), dict) else {}
    scope_src = strip_coding_noise(_clean_text(must_no.get("answer")))
    if not scope_src:
        f_gates = norm.get("f_gates") if isinstance(norm.get("f_gates"), dict) else {}
        root_words = [
            strip_coding_noise(str(r))
            for r in (f_gates.get("allowed_roots") or [])
            if isinstance(r, str) and "." not in r and "/" not in r
        ]
        root_words = [r for r in root_words if r]
        scope_src = (
            f"限定在已声明模块边界（{'、'.join(root_words)}）内执行"
            if root_words
            else "限定在已声明模块与契约边界内执行"
        )
    goal_clean = _extract_clean_complete_sentence(
        why_clean or "收口本变更目标并保持核心契约闭合",
        max_len=56,
    )
    background_and_goals = {
        "pain_point": _extract_pain_point_sentence(quote_parts, fallback=goal_clean, max_len=68),
        "goal": goal_clean,
        "scope_boundary": _extract_clean_complete_sentence(scope_src, max_len=72, strip_leading_no=True),
    }

    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    all_mods = [m for m in (arch.get("modules") or []) if isinstance(m, dict) and _is_nonempty_str(m.get("id"))]
    mod_by_id = {str(m["id"]): m for m in all_mods}
    selected_ids, pruned_keep_count, topo_order, topo_walk = _build_arch_subgraph_and_topo_walkthrough(norm, [])
    changed_mods_count = sum(1 for m in all_mods if m.get("op", "keep") != "keep")
    components: list[dict] = []
    for mod_id in selected_ids:
        mod = mod_by_id.get(mod_id) or {}
        role_clean = strip_coding_noise(_clean_text(mod.get("role")))
        op_val = str(mod.get("op") or "keep")
        components.append({
            "id": mod_id,
            "name": _node_label(mod, "label", role_clean or mod_id, 8),
            "responsibility": _clip_brief_text(role_clean or f"承担 {mod_id} 核心职责", 140),
            "change": op_val if op_val in _VALID_OPS else "keep",
        })
    mech_titles = [
        _compact_node_phrase(
            _sanitize_projected_mechanism_text(str(x.get("title") or "")),
            max_chars=12,
            is_question=False,
        )
        for x in (*sequences, *[s for s in state_machines if str(s.get("id") or "") in active_sm_ids])
        if _is_nonempty_str(x.get("title"))
    ]
    mech_titles = [t for t in mech_titles if t]
    if changed_mods_count > 0 and mech_titles:
        tech_overview = _ensure_complete_period(
            f"调整 {changed_mods_count} 个核心模块，落地{'与'.join(mech_titles[:2])}等 {len(mech_titles)} 项核心机制"
        )
    elif changed_mods_count > 0:
        tech_overview = _ensure_complete_period(
            f"围绕 {changed_mods_count} 个变更模块收口契约边界，其余 {pruned_keep_count} 个底座模块保持不变"
        )
    elif mech_titles:
        tech_overview = _ensure_complete_period(f"聚焦{'与'.join(mech_titles[:2])}等 {len(mech_titles)} 项核心机制演进")
    else:
        tech_overview = "聚焦关键模块职责边界与核心契约收口。"
    conceptual_architecture = {
        "overview": tech_overview,
        "components": components,
        "walkthrough": topo_walk,
        "selected_module_ids": selected_ids,
        "pruned_keep_count": pruned_keep_count,
        "topo_order": topo_order,
    }

    core_algorithms = []
    for s_idx, seq in enumerate(sequences):
        seq_id = str(seq.get("id") or "SEQ-CORE")
        core_algorithms.append(_purify_sequence_mechanism(seq, f"unit:sequence:{seq_id}", seq_idx=s_idx))
    for sm_idx, sm in enumerate(state_machines):
        sm_id = str(sm.get("id") or "SM-CORE")
        if sm_id in active_sm_ids or not sequences:
            core_algorithms.append(_purify_state_machine_mechanism(sm, f"unit:state_machine:{sm_id}", sm_idx=sm_idx))
    if not core_algorithms:
        fallback_pre = "接收变更输入并核对既定边界条件"
        fallback_mechs = [_clip_brief_text(goal_clean, 220)]
        fallback_inv = "变更后外部契约闭合且无未声明副作用"
        fallback_alg: dict = {
            "id": "ALG-LEGACY-CORE",
            "unit_id": "unit:algorithm:ALG-LEGACY-CORE",
            "title": _clip_brief_text(f"{norm.get('change', '变更')}核心裁决机制", 60),
            "diagram_ref": "",
            "diagram_kind": "none",
            "preconditions": fallback_pre,
            "core_mechanics": fallback_mechs,
            "invariants": fallback_inv,
            "steps": _build_algorithm_steps(fallback_pre, fallback_mechs, fallback_inv),
            "leaves": [],
        }
        fallback_alg["graph_model"] = _build_decision_flow_graph_model(fallback_alg, None, "core_logic")
        core_algorithms.append(fallback_alg)

    return {
        "source_mode": "purified_legacy",
        "background_and_goals": background_and_goals,
        "conceptual_architecture": conceptual_architecture,
        "core_algorithms": core_algorithms,
        "tradeoffs": _synthesize_tradeoffs_from_adrs(adrs, goal_clean),
        "supplementary_mechanisms": {},
        "core_suite_posture": core_suite_posture,
    }


def build_canonical_review_projection(
    plan: dict,
    probe: dict = None,
    git_diff: dict = None,
    counterexamples: dict = None,
    *,
    model_context: dict | None = None,
) -> dict:
    """构建面向 Archify 控制台的规范化无损审阅投影字典。"""
    norm = normalize_plan(plan)
    change_name = str(norm.get("change") or "")
    why = str(norm.get("why") or "")
    plan_sha = semantic_hash(norm)
    ack_dig = review_ack_digest(norm)
    units = derive_review_units(norm)
    checkpoints = derive_review_checkpoints(norm)

    unit_bijection_map: dict[str, dict] = {
        u["unit_id"]: {
            "unit_id": u["unit_id"],
            "panel_id": safe_archify_id(f"panel_{u['unit_id']}"),
            "kind": u["kind"],
            "title": u["title"],
            "high_risk": bool(u.get("high_risk")),
            "checkpoint_ids": list(u["checkpoint_ids"]),
            "leaves": list(u["leaves"]),
        }
        for u in units
    }

    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    modules = [m for m in (arch.get("modules") or []) if isinstance(m, dict) and _is_nonempty_str(m.get("id"))]
    mod_by_id = {str(m["id"]): m for m in modules}
    declared_edges = [
        e for e in (arch.get("edges") or [])
        if isinstance(e, dict) and _is_nonempty_str(e.get("from")) and _is_nonempty_str(e.get("to"))
    ]
    state_ownership = [s for s in (arch.get("state_ownership") or []) if isinstance(s, dict)]
    assigned_edges = _assign_edge_ids(declared_edges)
    implicit_edges = _derive_implicit_probe_edges(modules, declared_edges, probe)

    base_mod_ids = {str(m["id"]) for m in modules if m.get("op", "keep") in ("keep", "modify", "remove")}
    head_mod_ids = {str(m["id"]) for m in modules if m.get("op", "keep") in ("keep", "modify", "add")}

    base_comps = [_build_archify_component(m, include_change=False, snapshot_side="base") for m in modules if str(m["id"]) in base_mod_ids]
    head_comps = [_build_archify_component(m, include_change=False, snapshot_side="head") for m in modules if str(m["id"]) in head_mod_ids]
    merged_comps = [_build_archify_component(m, include_change=True, snapshot_side="merged") for m in modules]

    base_conns = [
        _build_archify_connection(e, eid, mod_by_id, include_change=False, snapshot_side="base")
        for eid, e in assigned_edges
        if e.get("op", "keep") in ("keep", "modify", "remove")
        and str(e["from"]) in base_mod_ids
        and str(e["to"]) in base_mod_ids
    ]
    head_conns = [
        _build_archify_connection(e, eid, mod_by_id, include_change=False, snapshot_side="head")
        for eid, e in assigned_edges
        if e.get("op", "keep") in ("keep", "modify", "add")
        and str(e["from"]) in head_mod_ids
        and str(e["to"]) in head_mod_ids
    ]
    merged_conns = [
        _build_archify_connection(e, eid, mod_by_id, include_change=True)
        for eid, e in assigned_edges
    ] + [_build_implicit_connection(imp) for imp in implicit_edges]

    base_spec = _build_archify_spec(
        title=f"{change_name} — Base Architecture",
        output_name="base.architecture.html",
        components=base_comps,
        connections=base_conns,
    )
    head_spec = _build_archify_spec(
        title=f"{change_name} — Head Architecture",
        output_name="head.architecture.html",
        components=head_comps,
        connections=head_conns,
    )
    merged_spec = _build_archify_spec(
        title=f"{change_name} — Merged Architecture",
        output_name="merged.architecture.html",
        components=merged_comps,
        connections=merged_conns,
    )

    one_hop_subgraphs = _build_one_hop_subgraphs(
        change_name=change_name,
        modules=modules,
        mod_by_id=mod_by_id,
        assigned_edges=assigned_edges,
        implicit_edges=implicit_edges,
        state_ownership=state_ownership,
    )

    adrs = [a for a in (norm.get("adrs") or []) if isinstance(a, dict)]
    core_logic = norm.get("core_logic") if isinstance(norm.get("core_logic"), dict) else {}
    sequences = [s for s in (core_logic.get("sequences") or []) if isinstance(s, dict)]
    state_machines = [s for s in (core_logic.get("state_machines") or []) if isinstance(s, dict)]
    domains = [d for d in (norm.get("domains") or []) if isinstance(d, dict)]
    all_leaves: list[dict] = []
    for dom in domains:
        dom_id = str(dom.get("id") or "")
        for leaf in dom.get("leaves") or []:
            if isinstance(leaf, dict):
                all_leaves.append({
                    "domain_id": dom_id,
                    "full_id": f"{dom_id}#{leaf.get('id', '')}",
                    "goal": leaf.get("goal", ""),
                    "depends_on": list(leaf.get("depends_on") or []),
                    "touches": list(leaf.get("touches") or []),
                    "verify": leaf.get("verify", ""),
                    "symptom_ids": list(leaf.get("symptom_ids") or []),
                })

    ce_doc = counterexamples if isinstance(counterexamples, dict) else {}
    hard_blocks = [hb for hb in (ce_doc.get("hard_blocks") or []) if isinstance(hb, dict)]
    soft_ces = [ce for ce in (ce_doc.get("counterexamples") or []) if isinstance(ce, dict)]

    eff_cs = resolve_effective_core_suite(norm)
    raw_cs = norm.get("core_suite")
    if eff_cs is not None:
        core_suite_proj = copy.deepcopy(eff_cs)
    elif isinstance(raw_cs, dict) and str(raw_cs.get("op") or "").strip() == "remove":
        core_suite_proj = copy.deepcopy(raw_cs)
    else:
        core_suite_proj = None

    summary_buckets = {
        "components": _count_ops(modules),
        "connections": _count_ops(declared_edges),
        "state_ownership": _count_ops(state_ownership),
        "implicit_probe_edges": len(implicit_edges),
        "adrs": len(adrs),
        "sequences": len(sequences),
        "state_machines": len(state_machines),
        "leaves": len(all_leaves),
        "stage_b_hard_blocks": len(hard_blocks),
        "stage_b_soft_counterexamples": len(soft_ces),
        "core_suite_guarded": 1 if eff_cs is not None else 0,
    }

    attention_slices: list[dict] = []

    for idx, hb in enumerate(hard_blocks):
        hb_id = str(hb.get("id") or f"hb-{idx}")
        attention_slices.append({
            "slice_id": safe_archify_id(f"slice_hb_{hb_id}"),
            "kind": "stage_b_hard_block",
            "priority": 1,
            "title": f"Stage-B Hard Block {hb_id}: {hb.get('code', '')}".strip(),
            "detail": str(hb.get("message") or ""),
            "item": copy.deepcopy(hb),
            "leaves": [],
        })

    for idx, ce in enumerate(soft_ces):
        ce_id = str(ce.get("id") or f"ce-{idx}")
        attention_slices.append({
            "slice_id": safe_archify_id(f"slice_ce_{ce_id}"),
            "kind": "stage_b_counterexample",
            "priority": 2,
            "title": f"Stage-B Counterexample {ce_id}: {ce.get('kind', '')}".strip(),
            "detail": str(ce.get("summary") or ""),
            "item": copy.deepcopy(ce),
            "leaves": [],
        })

    arch_unit = unit_bijection_map.get("unit:architecture:diff")
    for sub in one_hop_subgraphs:
        entry: dict = {
            "slice_id": safe_archify_id(f"slice_{sub['id']}"),
            "kind": "architecture_subgraph",
            "priority": 3,
            "subgraph_id": sub["id"],
            "title": sub["title"],
            "detail": (
                f"changed={','.join(sub['changed_modules'])} | "
                f"neighbors={','.join(sub['neighbor_modules'])} | "
                f"implicit_channels={','.join(sub['implicit_channels'])}"
            ),
            "changed_modules": list(sub["changed_modules"]),
            "neighbor_modules": list(sub["neighbor_modules"]),
            "implicit_channels": list(sub["implicit_channels"]),
            "leaves": list(arch_unit["leaves"]) if arch_unit else [],
        }
        if arch_unit:
            entry["unit_id"] = arch_unit["unit_id"]
            entry["panel_id"] = arch_unit["panel_id"]
        attention_slices.append(entry)

    if arch_unit and not one_hop_subgraphs:
        attention_slices.append({
            "slice_id": safe_archify_id("slice_architecture_delta"),
            "kind": "architecture_delta",
            "priority": 3,
            "unit_id": arch_unit["unit_id"],
            "panel_id": arch_unit["panel_id"],
            "title": arch_unit["title"],
            "detail": f"state_ownership={len(state_ownership)} checkpoints={len(arch_unit['checkpoint_ids'])}",
            "leaves": list(arch_unit["leaves"]),
        })

    changed_states = [s for s in state_ownership if s.get("op", "keep") != "keep"]
    if changed_states:
        st_entry: dict = {
            "slice_id": safe_archify_id("slice_state_ownership"),
            "kind": "state_ownership",
            "priority": 3,
            "title": "State Ownership Changes",
            "detail": "; ".join(
                f"{s.get('id', '')} ({s.get('op', '')}/{s.get('kind', '')}) "
                f"owner={s.get('owner_module', '')} carrier={s.get('carrier', '')}"
                for s in changed_states
            ),
            "items": copy.deepcopy(changed_states),
            "leaves": list(arch_unit["leaves"]) if arch_unit else [],
        }
        if arch_unit:
            st_entry["unit_id"] = arch_unit["unit_id"]
            st_entry["panel_id"] = arch_unit["panel_id"]
        attention_slices.append(st_entry)

    for u in units:
        if u["kind"] == "adr":
            mapped = unit_bijection_map[u["unit_id"]]
            attention_slices.append({
                "slice_id": safe_archify_id(f"slice_{u['unit_id']}"),
                "kind": "adr",
                "priority": 4,
                "unit_id": mapped["unit_id"],
                "panel_id": mapped["panel_id"],
                "high_risk": mapped["high_risk"],
                "title": u["title"],
                "detail": u["impact_hint"],
                "leaves": list(mapped["leaves"]),
            })

    for u in units:
        if u["kind"] == "sequence":
            mapped = unit_bijection_map[u["unit_id"]]
            attention_slices.append({
                "slice_id": safe_archify_id(f"slice_{u['unit_id']}"),
                "kind": "sequence",
                "priority": 5,
                "unit_id": mapped["unit_id"],
                "panel_id": mapped["panel_id"],
                "high_risk": mapped["high_risk"],
                "title": u["title"],
                "detail": u["impact_hint"],
                "leaves": list(mapped["leaves"]),
            })

    for u in units:
        if u["kind"] == "state_machine":
            mapped = unit_bijection_map[u["unit_id"]]
            attention_slices.append({
                "slice_id": safe_archify_id(f"slice_{u['unit_id']}"),
                "kind": "state_machine",
                "priority": 6,
                "unit_id": mapped["unit_id"],
                "panel_id": mapped["panel_id"],
                "high_risk": mapped["high_risk"],
                "title": u["title"],
                "detail": u["impact_hint"],
                "leaves": list(mapped["leaves"]),
            })

    if all_leaves or git_diff:
        attention_slices.append({
            "slice_id": safe_archify_id("slice_work_orders_and_diff"),
            "kind": "work_orders_and_diff",
            "priority": 7,
            "title": "Work Orders and Diff Reference",
            "detail": f"domains={len(domains)} leaves={len(all_leaves)}",
            "leaves_detail": all_leaves,
            "git_diff": copy.deepcopy(git_diff) if git_diff is not None else {},
            "leaves": [lf["full_id"] for lf in all_leaves],
        })

    result = {
        "change": change_name,
        "why": why,
        "plan_semantic_sha256": plan_sha,
        "ack_digest": ack_dig,
        "units": units,
        "checkpoints": checkpoints,
        "unit_bijection_map": unit_bijection_map,
        "base_architecture_spec": base_spec,
        "head_architecture_spec": head_spec,
        "merged_architecture_spec": merged_spec,
        "one_hop_subgraphs": one_hop_subgraphs,
        "implicit_edges": implicit_edges,
        "summary_buckets": summary_buckets,
        "attention_slices": attention_slices,
        "core_suite": core_suite_proj,
        "executive_brief": build_executive_brief_projection(norm),
    }
    if isinstance(norm.get("model_binding"), dict) or model_context is not None:
        result["model_binding"] = (
            copy.deepcopy(norm["model_binding"])
            if isinstance(norm.get("model_binding"), dict)
            else None
        )
        result["model_context"] = copy.deepcopy(model_context)
    return result


def check_signoff_impact(old_plan: dict, new_plan: dict) -> dict:
    """比较新旧计划的语义摘要并判定是否需要重新签核及变更原因。"""
    old_norm = normalize_plan(old_plan)
    new_norm = normalize_plan(new_plan)
    old_sha = semantic_hash(old_norm)
    new_sha = semantic_hash(new_norm)
    if old_sha == new_sha:
        return {
            "resign_required": False,
            "reasons": [],
            "old_sha256": old_sha,
            "new_sha256": new_sha,
        }

    reasons: list[str] = []
    old_mb = old_norm.get("model_binding") if isinstance(old_norm.get("model_binding"), dict) else None
    new_mb = new_norm.get("model_binding") if isinstance(new_norm.get("model_binding"), dict) else None
    if (old_mb is None) != (new_mb is None):
        reasons.append("model_binding_presence")
    elif old_mb is not None and new_mb is not None:
        for field in (
            "base_revision",
            "selected_candidate",
            "target_revision",
            "delta_digest",
            "model_delta",
            "high_level_decisions",
            "confirmed_targets",
        ):
            if old_mb.get(field) != new_mb.get(field):
                reasons.append(f"model_binding.{field}")

    for key in (
        "schema_version",
        "change",
        "why",
        "symptom",
        "adrs",
        "architecture",
        "core_logic",
        "contracts",
        "f_gates",
        "domains",
        "expected_breaks",
        "allow_test_touches",
        "design_brief",
        "core_suite",
        "min_mutation_kill_rate",
        "critical_ports",
        "applicable_scenarios",
    ):
        if old_norm.get(key) != new_norm.get(key):
            reasons.append(key)

    if not reasons:
        reasons.append("semantic_sha256_changed")
    return {
        "resign_required": True,
        "reasons": reasons,
        "old_sha256": old_sha,
        "new_sha256": new_sha,
    }


def _sanitize_brief_text(text: str, max_len: int, fallback: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        raw = fallback
    cleaned = raw.replace("->", "至").replace("=>", "转为").replace("`", "")
    cleaned = _CODE_DEF_RE.sub("核心流程", cleaned)
    cleaned = _CODE_TYPED_SIG_RE.sub("目标接口", cleaned)
    cleaned = _CODE_RET_ARROW_RE.sub(")", cleaned)
    cleaned = _CODING_KV_RE.sub("", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;，；")
    if not cleaned:
        cleaned = fallback
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip()
    return cleaned or fallback


def _sanitize_brief_title(text: str, max_len: int, fallback: str) -> str:
    cleaned = _sanitize_brief_text(text, max_len, fallback)
    if _MECHANICAL_TITLE_RE.match(cleaned):
        cleaned = _sanitize_brief_text(f"目标项 {cleaned}", max_len, fallback)
    return cleaned


def _safe_module_label(raw_label: str, fallback: str = "模块") -> str:
    cleaned = str(raw_label or "").strip() or fallback
    clamped = _clamp_label(cleaned, NODE_LABEL_MAX_WIDTH, fallback)
    while clamped and display_width(clamped.strip().rstrip("？?")) > NODE_LABEL_MAX_WIDTH:
        clamped = clamped[:-1].rstrip("_- ")
    return clamped or fallback


def _safe_single_file_touch(
    raw_path: str,
    fallback: str,
    allow_test_touches: bool,
    root_path: Path | None,
) -> str:
    candidate = _norm_rel_path(str(raw_path or "").split("#", 1)[0])
    if not candidate or candidate in (".", "..") or candidate.startswith("/") or ".." in candidate.split("/"):
        return fallback
    if root_path is not None and (root_path / candidate).is_dir():
        return fallback
    if not allow_test_touches and _is_test_touch_path(candidate):
        return fallback
    return candidate


def _extract_diff_op_maps(diff: dict) -> tuple[dict[str, str], list[dict], dict[str, str], dict[str, str]]:
    comp_ops: dict[str, str] = {}
    removed_comps: list[dict] = []
    edge_ops: dict[str, str] = {}
    state_ops: dict[str, str] = {}
    structure = ((diff.get("dimensions") or {}).get("structure") or {}) if isinstance(diff, dict) else {}

    def _record(item: dict, op: str) -> None:
        if not isinstance(item, dict):
            return
        kind = str(item.get("kind") or "")
        oid = str(item.get("id") or "")
        if kind == "component":
            if op == "remove":
                obj = item.get("object")
                if isinstance(obj, dict) and obj.get("id"):
                    removed_comps.append(copy.deepcopy(obj))
            elif oid:
                comp_ops[oid] = op
        elif kind == "edge" and oid:
            edge_ops[oid] = op
        elif kind == "state_ownership" and oid:
            state_ops[oid] = op

    for item in structure.get("added") or []:
        _record(item, "add")
    for item in structure.get("modified") or []:
        _record(item, "modify")
    for item in structure.get("renamed") or []:
        if isinstance(item, dict) and item.get("to_id"):
            kind = str(item.get("kind") or "")
            to_id = str(item["to_id"])
            if kind == "component":
                comp_ops[to_id] = "modify"
            elif kind == "edge":
                edge_ops[to_id] = "modify"
            elif kind == "state_ownership":
                state_ops[to_id] = "modify"
    for item in structure.get("removed") or []:
        _record(item, "remove")
    return comp_ops, removed_comps, edge_ops, state_ops


def _synthetic_delta_from_diff(diff: dict, candidate_id: str, base_rev: str, change_name: str) -> dict:
    ops: list[dict] = []
    dimensions = diff.get("dimensions") if isinstance(diff.get("dimensions"), dict) else {}
    for dim_name in sorted(dimensions.keys()):
        sec = dimensions.get(dim_name)
        if not isinstance(sec, dict):
            continue
        for item in sec.get("added") or []:
            if isinstance(item, dict):
                ops.append({
                    "op": "add",
                    "kind": str(item.get("kind") or "component"),
                    "id": str(item.get("id") or ""),
                    "object": copy.deepcopy(item.get("object") or {}),
                })
        for item in sec.get("removed") or []:
            if isinstance(item, dict):
                ops.append({
                    "op": "remove",
                    "kind": str(item.get("kind") or "component"),
                    "id": str(item.get("id") or ""),
                })
        for item in sec.get("modified") or []:
            if isinstance(item, dict):
                patch = {}
                for chg in item.get("changes") or []:
                    if isinstance(chg, dict) and chg.get("field"):
                        patch[str(chg["field"])] = copy.deepcopy(chg.get("after"))
                ops.append({
                    "op": "modify",
                    "kind": str(item.get("kind") or "component"),
                    "id": str(item.get("id") or ""),
                    "patch": patch,
                })
    return {
        "schema_version": discovery_engine.DELTA_SCHEMA_VERSION,
        "base_revision": base_rev,
        "candidate_id": candidate_id,
        "change": change_name,
        "operations": ops,
    }


def _collect_blockers(actions: dict) -> list[dict]:
    blockers: list[dict] = []
    state = str(actions.get("state") or "")

    def _append_item(item, kind: str, default_detail: str, remediation: str) -> None:
        if isinstance(item, dict):
            entry = copy.deepcopy(item)
            if "kind" in entry and entry["kind"] != kind:
                entry["item_kind"] = entry["kind"]
            entry["kind"] = kind
            if not isinstance(entry.get("detail"), str) or not entry["detail"].strip():
                entry["detail"] = str(
                    entry.get("summary")
                    or entry.get("message")
                    or entry.get("reason")
                    or entry.get("title")
                    or entry.get("topic")
                    or entry.get("path")
                    or entry.get("object_id")
                    or entry.get("contribution_id")
                    or entry.get("research_id")
                    or default_detail
                )
            if not isinstance(entry.get("remediation"), str) or not entry["remediation"].strip():
                entry["remediation"] = remediation
            blockers.append(entry)
        else:
            blockers.append({
                "kind": kind,
                "detail": str(item) if item else default_detail,
                "remediation": remediation,
            })

    if actions.get("fuse_halted") or state == "FUSE_HALTED":
        blockers.append({
            "kind": "fuse_halted",
            "detail": str(actions.get("summary") or "fuse halted"),
            "remediation": "先排查并解除熔断状态后再重新评估编译准备度",
        })

    for key, kind, default_detail, remediation in (
        (
            "conflicts",
            "conflict",
            "model candidate or source conflict detected",
            "解决候选增量或候选源冲突（基线过期需执行 rebase）后再编译",
        ),
        (
            "pending_research_merges",
            "pending_research_merge",
            "collected research task pending merge",
            "先完成待合入调研任务的 merge_research 裁决后再编译",
        ),
        (
            "blocking_questions",
            "blocking_question",
            "blocking decision or feedback awaits resolution",
            "先拍板阻塞取舍、选定候选或结案阻塞审阅反馈后再编译",
        ),
        (
            "stale_confirmations",
            "stale_confirmation",
            "local confirmation is stale",
            "重新确认受影响的候选对象后再编译",
        ),
        (
            "challenged_hypotheses",
            "challenged_hypothesis",
            "active hypothesis remains challenged by counter-evidence",
            "先针对反证挑战修订、替换或明确驳回受挑战假设后再编译",
        ),
        (
            "unverified_critical_hypotheses",
            "unverified_critical_hypothesis",
            "critical hypothesis lacks verifying evidence",
            "补充关键假设的验证证据或调整关键性标记后再编译",
        ),
    ):
        for item in actions.get(key) or []:
            _append_item(item, kind, default_detail, remediation)

    if state == "CHALLENGED_HYPOTHESIS_UNRESOLVED" and not any(
        b.get("kind") == "challenged_hypothesis" for b in blockers
    ):
        blockers.append({
            "kind": "challenged_hypothesis",
            "detail": str(actions.get("summary") or "active hypothesis remains challenged by counter-evidence"),
            "remediation": "先针对反证挑战修订、替换或明确驳回受挑战假设后再编译",
        })

    raw_blocking_research = actions.get("blocking_research")
    if isinstance(raw_blocking_research, list) and raw_blocking_research:
        for item in raw_blocking_research:
            _append_item(
                item,
                "blocking_research",
                "blocking research task is still open",
                "先收集并合入或显式终止阻塞调研任务后再编译",
            )
    else:
        for item in actions.get("next_actions") or []:
            if (
                isinstance(item, dict)
                and item.get("blocking")
                and item.get("research_id")
                and item.get("action") in ("continue_research", "collect_or_terminate")
            ):
                _append_item(
                    item,
                    "blocking_research",
                    "blocking research task is still open",
                    "先收集并合入或显式终止阻塞调研任务后再编译",
                )

    drift_report = actions.get("drift_report") if isinstance(actions.get("drift_report"), dict) else {}
    drift_blocking = (
        bool(drift_report.get("has_blocking_drift"))
        if "has_blocking_drift" in drift_report
        else bool(drift_report.get("has_drift"))
    )
    if state == "DRIFT_REVIEW_REQUIRED" or drift_blocking:
        findings = drift_report.get("blocking_findings") or drift_report.get("findings") or []
        if findings:
            for finding in findings:
                _append_item(
                    finding,
                    "blocking_code_drift",
                    "blocking code drift detected in impacted scope",
                    "核实影响闭包内的代码变更，同步更新基线模型或重跑受影响证据后再编译",
                )
        else:
            blockers.append({
                "kind": "blocking_code_drift",
                "detail": str(actions.get("summary") or "blocking code drift detected in impacted scope"),
                "remediation": "核实影响闭包内的代码变更，同步更新基线模型或重跑受影响证据后再编译",
            })

    if state == "EXPLORATION_REQUIRED":
        blockers.append({
            "kind": "exploration_incomplete",
            "detail": str(actions.get("summary") or "no positive goal or non-empty target delta established yet"),
            "remediation": "先完成探索调研并确立正向变更目标与有效候选增量后再编译",
        })
    elif state == "EXPLORATION_COMPLETE":
        blockers.append({
            "kind": "exploration_only_mode",
            "detail": str(actions.get("summary") or "exploration-only mode cannot compile an execution plan"),
            "remediation": "将协作模式升级为变更模式（如 rough_idea / single_request）并提供非空候选增量后再编译",
        })
    elif state == "TARGET_DELTA_REQUIRED":
        blockers.append({
            "kind": "empty_target_delta",
            "detail": str(actions.get("summary") or "selected candidate contains no target delta operations"),
            "remediation": "为选定候选补充非空 operations 或物化 diff 变更后再编译",
        })

    if actions.get("ready_to_compile") is not True and not blockers:
        blockers.append({
            "kind": (state or "not_ready").lower(),
            "detail": str(actions.get("summary") or "collaboration state is not ready to compile"),
            "remediation": "先消除阻断项并使 evaluate_change_readiness 返回 ready_to_compile=True",
        })
    return blockers


def _extract_high_level_decisions(collab_state: dict, target_model: dict) -> list[dict]:
    decisions: list[dict] = []
    seen_ids: set[str] = set()
    for td in sorted(
        (t for t in (collab_state.get("tradeoffs") or []) if isinstance(t, dict) and t.get("status") == "resolved"),
        key=lambda x: str(x.get("tradeoff_id") or ""),
    ):
        tid = str(td.get("tradeoff_id") or "").strip()
        if not tid or tid in seen_ids:
            continue
        seen_ids.add(tid)
        resolution = td.get("resolution") if isinstance(td.get("resolution"), dict) else {}
        dep_vers = resolution.get("dependency_versions") if isinstance(resolution.get("dependency_versions"), dict) else {}
        title = str(td.get("title") or tid).strip()
        choice = td.get("chosen_option")
        decisions.append(_normalize_decision_entry({
            "id": tid,
            "title": title,
            "choice": choice,
            "dependency_versions": dep_vers,
        }))

    for dec in sorted(
        (d for d in (target_model.get("decisions") or []) if isinstance(d, dict)),
        key=lambda x: str(x.get("id") or ""),
    ):
        did = str(dec.get("id") or "").strip()
        if not did or did in seen_ids:
            continue
        seen_ids.add(did)
        title = str(dec.get("title") or did).strip()
        choice = dec.get("decision") if dec.get("decision") is not None else dec.get("choice", title)
        decisions.append(_normalize_decision_entry({
            "id": did,
            "title": title,
            "choice": choice,
            "dependency_versions": dec.get("dependency_versions") if isinstance(dec.get("dependency_versions"), dict) else {},
        }))

    decisions.sort(key=lambda d: (d["id"], d["title"], d["content_sha256"]))
    return decisions


def _extract_confirmed_targets(collab_state: dict) -> dict[str, dict]:
    latest_by_target: dict[str, dict] = {}
    for conf in collab_state.get("confirmations") or []:
        if not isinstance(conf, dict):
            continue
        if conf.get("status") == "superseded":
            continue
        tid = str(conf.get("target_id") or "").strip()
        if tid:
            latest_by_target[tid] = conf
    out: dict[str, dict] = {}
    for tid in sorted(latest_by_target.keys()):
        conf = latest_by_target[tid]
        raw_deps = conf.get("dependency_versions")
        deps = (
            {str(k): str(v) for k, v in sorted(raw_deps.items(), key=lambda kv: str(kv[0]))}
            if isinstance(raw_deps, dict)
            else {}
        )
        out[tid] = {
            "confirmation_id": str(conf.get("confirmation_id") or ""),
            "content_sha256": str(conf.get("content_sha256") or ""),
            "dependency_versions": deps,
            "base_revision": str(conf.get("base_revision") or ""),
            "status": str(conf.get("status") or "valid"),
        }
    return out


def _compile_domains_and_leaves(
    target_model: dict,
    witness_script: str,
    allow_test_touches: bool,
    root_path: Path | None,
) -> tuple[list[dict], set[str], str, dict[str, str]]:
    raw_domains = target_model.get("domains") if isinstance(target_model.get("domains"), dict) else {}
    arch = target_model.get("architecture") if isinstance(target_model.get("architecture"), dict) else {}
    comps = [c for c in (arch.get("components") or []) if isinstance(c, dict) and _is_nonempty_str(c.get("id"))]

    comps_by_dom: dict[str, list[dict]] = {}
    for comp in sorted(comps, key=lambda c: str(c["id"])):
        did = str(comp.get("domain") or "").strip()
        comps_by_dom.setdefault(did, []).append(comp)

    domains_out: list[dict] = []
    all_leaf_ids: set[str] = set()
    dom_primary_leaf: dict[str, str] = {}
    comp_to_leaf: dict[str, str] = {}
    dom_deps_raw: list[tuple[str, list[str]]] = []

    sorted_dom_keys = sorted(raw_domains.keys())
    if not sorted_dom_keys:
        fallback_touch = "model/target.json"
        if comps:
            fallback_touch = _safe_single_file_touch(
                str(comps[0].get("path_prefix") or comps[0].get("code_path") or ""),
                fallback_touch,
                allow_test_touches,
                root_path,
            )
        leaf_id = "01.1"
        full_id = f"01-target#{leaf_id}"
        domains_out.append({
            "id": "01-target",
            "milestone": "目标实现",
            "responsibility": "落地选定模型目标",
            "depends_on": [],
            "interface": "target",
            "forbidden": "不绕过签核与冲突门禁",
            "capability": "target",
            "leaves": [
                {
                    "id": leaf_id,
                    "goal": "按已确认模型目标完成实现与验证",
                    "symptom_ids": ["S1"],
                    "depends_on": [],
                    "touches": [fallback_touch],
                    "verify": witness_script,
                    "anchors": {"pos": [], "neg": [], "consumer": ""},
                    "weight": 1.0,
                }
            ],
        })
        all_leaf_ids.add(full_id)
        for comp in comps:
            comp_to_leaf[str(comp["id"])] = full_id
        return domains_out, all_leaf_ids, full_id, comp_to_leaf

    for d_idx, did in enumerate(sorted_dom_keys, start=1):
        dobj = raw_domains[did] if isinstance(raw_domains[did], dict) else {}
        dom_id = str(dobj.get("id") or did).strip() or f"dom-{d_idx}"
        safe_dom = re.sub(r"[^a-zA-Z0-9_-]+", "_", dom_id).strip("_") or f"dom_{d_idx}"
        dom_comps = comps_by_dom.get(dom_id, [])
        if dom_id != did:
            dom_comps = dom_comps + [c for c in comps_by_dom.get(did, []) if c not in dom_comps]

        touches_to_comps: dict[str, list[str]] = {}
        for comp in dom_comps:
            cid = str(comp["id"])
            raw_path = str(comp.get("path_prefix") or comp.get("code_path") or "").strip()
            touch = _safe_single_file_touch(raw_path, f"model/{safe_dom}.json", allow_test_touches, root_path)
            touches_to_comps.setdefault(touch, []).append(cid)

        leaves_out: list[dict] = []
        if touches_to_comps:
            for l_idx, (touch, cids) in enumerate(sorted(touches_to_comps.items()), start=1):
                lid = f"{d_idx:02d}.{l_idx}"
                full_id = f"{dom_id}#{lid}"
                leaves_out.append({
                    "id": lid,
                    "goal": str(dobj.get("responsibility") or dobj.get("title") or f"实现 {','.join(cids)}").strip(),
                    "symptom_ids": ["S1"],
                    "depends_on": [],
                    "touches": [touch],
                    "verify": witness_script,
                    "anchors": {"pos": [], "neg": [], "consumer": ""},
                    "weight": 1.0,
                })
                all_leaf_ids.add(full_id)
                for cid in cids:
                    comp_to_leaf[cid] = full_id
        else:
            lid = f"{d_idx:02d}.1"
            full_id = f"{dom_id}#{lid}"
            leaves_out.append({
                "id": lid,
                "goal": str(dobj.get("responsibility") or dobj.get("title") or f"实现域 {dom_id}").strip(),
                "symptom_ids": ["S1"],
                "depends_on": [],
                "touches": [f"model/{safe_dom}.json"],
                "verify": witness_script,
                "anchors": {"pos": [], "neg": [], "consumer": ""},
                "weight": 1.0,
            })
            all_leaf_ids.add(full_id)

        dom_primary_leaf[dom_id] = f"{dom_id}#{leaves_out[0]['id']}"
        raw_ddeps = dobj.get("depends_on")
        if isinstance(raw_ddeps, list):
            dom_deps_raw.append((dom_id, [str(x).strip() for x in raw_ddeps if _is_nonempty_str(x)]))

        domains_out.append({
            "id": dom_id,
            "milestone": str(dobj.get("title") or dom_id).strip(),
            "responsibility": str(dobj.get("responsibility") or dobj.get("title") or dom_id).strip(),
            "depends_on": [],
            "interface": str(dobj.get("interface") or dobj.get("capability") or dom_id).strip(),
            "forbidden": str(dobj.get("forbidden") or "不绕过签核与冲突门禁").strip(),
            "capability": str(dobj.get("capability") or dom_id).strip(),
            "leaves": leaves_out,
        })

    # Attach acyclic leaf-level dependencies mapped from domain depends_on.
    dom_map = {d["id"]: d for d in domains_out}
    for dom_id, deps in dom_deps_raw:
        target_leaf = dom_map[dom_id]["leaves"][0]
        target_full = f"{dom_id}#{target_leaf['id']}"
        for dep in deps:
            dep_leaf = dep if dep in all_leaf_ids else dom_primary_leaf.get(dep)
            if not dep_leaf or dep_leaf == target_full or dep_leaf in target_leaf["depends_on"]:
                continue
            target_leaf["depends_on"].append(dep_leaf)
            if _find_cycle(leaf_graph({"domains": domains_out})) is not None:
                target_leaf["depends_on"].pop()

    first_leaf_id = f"{domains_out[0]['id']}#{domains_out[0]['leaves'][0]['id']}"
    for comp in comps:
        cid = str(comp["id"])
        comp_to_leaf.setdefault(cid, first_leaf_id)
    return domains_out, all_leaf_ids, first_leaf_id, comp_to_leaf


def _compile_architecture(
    target_model: dict,
    diff: dict,
    comp_to_leaf: dict[str, str],
    first_leaf_id: str,
) -> dict:
    arch = target_model.get("architecture") if isinstance(target_model.get("architecture"), dict) else {}
    comp_ops, removed_comps, edge_ops, state_ops = _extract_diff_op_maps(diff)

    modules_out: list[dict] = []
    seen_mod_ids: set[str] = set()

    def _build_mod(comp: dict, forced_op: str | None = None) -> dict | None:
        mid = str(comp.get("id") or "").strip()
        if not mid or mid in seen_mod_ids:
            return None
        seen_mod_ids.add(mid)
        mop = forced_op or str(comp_ops.get(mid) or comp.get("op") or "keep")
        if mop not in _VALID_OPS:
            mop = "keep"
        leaf_id = comp_to_leaf.get(mid, first_leaf_id)
        ports_out: list[dict] = []
        for p_idx, port in enumerate(comp.get("ports") or []):
            if not isinstance(port, dict):
                continue
            pname = str(port.get("name") or f"port_{p_idx + 1}").strip()
            psig = str(port.get("signature") or "()").strip()
            raw_syms = port.get("symbols")
            syms = [str(s).strip() for s in raw_syms if _is_nonempty_str(s)] if isinstance(raw_syms, list) else []
            if not syms:
                syms = [pname]
            pop = str(port.get("op") or mop)
            if pop not in _VALID_OPS:
                pop = mop
            ports_out.append({
                "name": pname,
                "signature": psig,
                "symbols": syms,
                "op": pop,
                "breaking": bool(port.get("breaking", False)),
                "leaves": [leaf_id],
            })
        if mop != "remove" and not ports_out:
            ports_out.append({
                "name": f"{safe_archify_id(mid)}_api",
                "signature": "()",
                "symbols": [mid],
                "op": mop,
                "breaking": False,
                "leaves": [leaf_id],
            })
        return {
            "id": mid,
            "label": _safe_module_label(str(comp.get("label") or comp.get("name") or mid), "模块"),
            "path_prefix": str(comp.get("path_prefix") or comp.get("code_path") or f"model/{mid}.json").strip(),
            "role": str(comp.get("role") or comp.get("responsibility") or mid).strip(),
            "op": mop,
            "ports": ports_out,
            "leaves": [leaf_id],
        }

    for comp in sorted(
        (c for c in (arch.get("components") or []) if isinstance(c, dict)),
        key=lambda c: str(c.get("id") or ""),
    ):
        built = _build_mod(comp)
        if built is not None:
            modules_out.append(built)

    for rcomp in sorted(removed_comps, key=lambda c: str(c.get("id") or "")):
        built = _build_mod(rcomp, forced_op="remove")
        if built is not None:
            modules_out.append(built)

    if not modules_out:
        modules_out.append({
            "id": "target_module",
            "label": "目标模块",
            "path_prefix": "model/target.json",
            "role": "承载选定模型目标",
            "op": "modify",
            "ports": [
                {
                    "name": "target_api",
                    "signature": "()",
                    "symbols": ["target_module"],
                    "op": "modify",
                    "breaking": False,
                    "leaves": [first_leaf_id],
                }
            ],
            "leaves": [first_leaf_id],
        })
        seen_mod_ids.add("target_module")

    edges_out: list[dict] = []
    active_pairs: set[tuple[str, str]] = set()
    for edge in arch.get("edges") or []:
        if not isinstance(edge, dict):
            continue
        src = str(edge.get("from") or "").strip()
        dst = str(edge.get("to") or "").strip()
        if not src or not dst or src == dst or src not in seen_mod_ids or dst not in seen_mod_ids:
            continue
        ekey = f"{src}->{dst}"
        eop = str(edge_ops.get(ekey) or edge_ops.get(f"edge:{ekey}") or edge.get("op") or "keep")
        if eop not in _VALID_OPS:
            eop = "keep"
        if eop != "remove":
            active_pairs.add((src, dst))
        edges_out.append({
            "from": src,
            "to": dst,
            "contract": str(edge.get("contract") or f"{src}_{dst}_api").strip(),
            "reason": str(edge.get("reason") or "模型声明依赖").strip(),
            "op": eop,
            "leaves": [comp_to_leaf.get(src, first_leaf_id)],
        })

    forbidden_out: list[dict] = []
    for fe in arch.get("forbidden_edges") or []:
        if not isinstance(fe, dict):
            continue
        src = str(fe.get("from") or "").strip()
        dst = str(fe.get("to") or "").strip()
        if not src or not dst or src not in seen_mod_ids or dst not in seen_mod_ids:
            continue
        if (src, dst) in active_pairs:
            continue
        forbidden_out.append({
            "from": src,
            "to": dst,
            "reason": str(fe.get("reason") or "禁止跨界依赖").strip(),
        })

    default_owner = modules_out[0]["id"]
    state_out: list[dict] = []
    seen_state_ids: set[str] = set()
    for s_idx, st in enumerate(arch.get("state_ownership") or [], start=1):
        if not isinstance(st, dict):
            continue
        sid = str(st.get("id") or f"state_{s_idx}").strip()
        if not sid or sid in seen_state_ids:
            continue
        seen_state_ids.add(sid)
        skind = str(st.get("kind") or "authority").strip()
        if skind not in _VALID_OWNERSHIP_KINDS:
            skind = "authority"
        owner = str(st.get("owner_module") or default_owner).strip()
        if owner not in seen_mod_ids:
            owner = default_owner
        sop = str(state_ops.get(sid) or st.get("op") or "keep")
        if sop not in _VALID_OPS:
            sop = "keep"
        fallback_meta = "project_model" if skind == "projection" else "-"
        derived = str(st.get("derived_from") or fallback_meta).strip()
        invalidated = str(st.get("invalidated_by") or fallback_meta).strip()
        rebuilt = str(st.get("rebuilt_by") or fallback_meta).strip()
        if skind == "projection":
            derived = "project_model" if derived == "-" else derived
            invalidated = "model_delta" if invalidated == "-" else invalidated
            rebuilt = "compile_target" if rebuilt == "-" else rebuilt
        state_out.append({
            "id": sid,
            "kind": skind,
            "carrier": str(st.get("carrier") or "openspec/model/manifest.json").strip(),
            "owner_module": owner,
            "op": sop,
            "derived_from": derived,
            "invalidated_by": invalidated,
            "rebuilt_by": rebuilt,
            "leaves": [comp_to_leaf.get(owner, first_leaf_id)],
        })

    if not state_out:
        state_out.append({
            "id": "state_project_model",
            "kind": "authority",
            "carrier": "openspec/model/manifest.json",
            "owner_module": default_owner,
            "op": "keep",
            "derived_from": "-",
            "invalidated_by": "-",
            "rebuilt_by": "-",
            "leaves": [first_leaf_id],
        })

    return {
        "strict_edges": True,
        "modules": modules_out,
        "edges": edges_out,
        "forbidden_edges": forbidden_out,
        "state_ownership": state_out,
    }


def _compile_core_logic(target_model: dict, first_leaf_id: str, modules: list[dict]) -> dict:
    raw_domains = target_model.get("domains") if isinstance(target_model.get("domains"), dict) else {}
    primary_mod = modules[0]["id"] if modules else "target_module"
    sequences: list[dict] = []
    seen_seq_ids: set[str] = set()
    for did in sorted(raw_domains.keys()):
        dobj = raw_domains[did] if isinstance(raw_domains[did], dict) else {}
        for mech in dobj.get("mechanisms") or []:
            if not isinstance(mech, dict) or not _is_nonempty_str(mech.get("id")):
                continue
            mid = str(mech["id"]).strip()
            if mid in seen_seq_ids:
                continue
            seen_seq_ids.add(mid)
            title = str(mech.get("title") or mid).strip()
            sequences.append({
                "id": mid,
                "title": title,
                "participants": ["User", primary_mod],
                "shared_prefix": [{"from": "User", "to": primary_mod, "action": "提交已确认目标"}],
                "fork": {
                    "divergence_point": "基线与选定目标变更对照",
                    "divergence_label": "目标变更",
                    "merge_label": "汇合确认",
                    "guard_before": "沿用既有基线",
                    "branch_before": [{"from": primary_mod, "to": "User", "action": "保留旧模型行为"}],
                    "guard_after": "应用选定目标",
                    "branch_after": [{"from": primary_mod, "to": "User", "action": f"执行 {title}"}],
                    "equivalence": "behavioral_change",
                },
                "shared_suffix": [{"from": primary_mod, "to": "User", "action": "校验契约并回读"}],
                "leaves": [first_leaf_id],
            })

    state_machines = [
        {
            "id": "SM-TARGET",
            "title": "目标编译与定稿状态流转",
            "states": ["DRAFT", "READY", "FINALIZED"],
            "invariants": ["存在未解决冲突不得定稿", "纯排版变更无需重签"],
            "transitions": [
                {
                    "id": "T0",
                    "from_state": "DRAFT",
                    "to_state": "READY",
                    "event": "协同收敛",
                    "guard": "无冲突且研究已合入",
                    "action": "锁定基线与目标增量",
                    "op": "add",
                    "failure_post": {
                        "disk": "保留原基线与协同状态",
                        "memory": "丢弃未完成编译结果",
                        "retry": "解决阻断后重试",
                    },
                    "leaves": [first_leaf_id],
                },
                {
                    "id": "T1",
                    "from_state": "READY",
                    "to_state": "FINALIZED",
                    "event": "签核校验",
                    "guard": "摘要与契约校验通过",
                    "action": "输出可执行计划",
                    "op": "add",
                    "failure_post": {
                        "disk": "保留原基线与协同状态",
                        "memory": "丢弃未完成编译结果",
                        "retry": "核对摘要后重试",
                    },
                    "leaves": [first_leaf_id],
                },
            ],
        }
    ]
    return {"sequences": sequences, "state_machines": state_machines}


def _compile_adrs(collab_state: dict, target_model: dict, why_text: str, first_leaf_id: str) -> list[dict]:
    adrs_out: list[dict] = []
    seen_ids: set[str] = set()

    for td in sorted(
        (t for t in (collab_state.get("tradeoffs") or []) if isinstance(t, dict) and t.get("status") == "resolved"),
        key=lambda x: str(x.get("tradeoff_id") or ""),
    ):
        tid = str(td.get("tradeoff_id") or "").strip()
        if not tid or tid in seen_ids:
            continue
        seen_ids.add(tid)
        chosen = str(td.get("chosen_option") or "").strip() or tid
        rejected = []
        for opt in td.get("options") or []:
            if not isinstance(opt, dict):
                continue
            oid = str(opt.get("id") or opt.get("label") or "").strip()
            if oid and oid != chosen:
                rejected.append({
                    "option": str(opt.get("label") or oid).strip(),
                    "reason": str(opt.get("reason") or f"未选定，采用 {chosen}").strip(),
                })
        if not rejected:
            rejected.append({"option": "保持未决状态", "reason": "阻断计划定稿与签核"})
        adrs_out.append({
            "id": tid,
            "title": str(td.get("title") or tid).strip(),
            "decision": f"选定方案 {chosen}",
            "rejected_alternatives": rejected,
            "tradeoff": str(td.get("background") or "需绑定确认版本并在变更时重签。").strip(),
            "high_risk": bool(td.get("blocking", False)),
            "leaves": [first_leaf_id],
        })

    for dec in sorted(
        (d for d in (target_model.get("decisions") or []) if isinstance(d, dict)),
        key=lambda x: str(x.get("id") or ""),
    ):
        did = str(dec.get("id") or "").strip()
        if not did or did in seen_ids:
            continue
        seen_ids.add(did)
        adrs_out.append({
            "id": did,
            "title": str(dec.get("title") or did).strip(),
            "decision": str(dec.get("decision") or dec.get("choice") or dec.get("title") or did).strip(),
            "rejected_alternatives": [
                {"option": "忽略模型决策约束", "reason": "导致执行计划与持久化模型脱节"}
            ],
            "tradeoff": str(dec.get("tradeoff") or "需同步维护依赖版本与摘要。").strip(),
            "high_risk": bool(dec.get("high_risk", False)),
            "leaves": [first_leaf_id],
        })

    if not adrs_out:
        adrs_out.append({
            "id": "ADR-1",
            "title": "绑定持久化模型目标",
            "decision": why_text,
            "rejected_alternatives": [
                {"option": "跳过模型绑定直接实施", "reason": "无法追溯基线、增量与高层决策"}
            ],
            "tradeoff": "需维护模型增量摘要与签核一致性。",
            "high_risk": False,
            "leaves": [first_leaf_id],
        })
    return adrs_out


def _compile_contracts(
    target_model: dict,
    witness_script: str,
    first_leaf_id: str,
    all_leaf_ids: set[str],
) -> list[dict]:
    contracts_out: list[dict] = []
    seen_ids: set[str] = set()
    for c_idx, item in enumerate(
        sorted(
            (c for c in (target_model.get("constraints") or []) if isinstance(c, dict)),
            key=lambda x: str(x.get("id") or ""),
        ),
        start=1,
    ):
        cid = str(item.get("id") or f"C{c_idx}").strip()
        if cid in seen_ids:
            cid = f"{cid}-{c_idx}"
        seen_ids.add(cid)
        kind = str(item.get("rule_kind") or item.get("kind") or "MUST").strip().upper()
        if kind not in ("MUST", "MUST-NOT"):
            kind = "MUST"
        leaf_ref = str(item.get("leaf") or first_leaf_id).strip()
        if leaf_ref != "-" and leaf_ref not in all_leaf_ids:
            leaf_ref = first_leaf_id
        witness = str(item.get("witness") or "test").strip()
        if witness not in ("test", "detector", "unjudged"):
            witness = "test"
        contracts_out.append({
            "id": cid,
            "kind": kind,
            "title": str(item.get("title") or cid).strip(),
            "when": str(item.get("when") or item.get("statement") or "执行选定目标变更").strip(),
            "then": str(item.get("then") or item.get("description") or item.get("statement") or "满足约束").strip(),
            "witness": witness,
            "leaf": leaf_ref,
            "test": str(item.get("test") or "symptom_witness").strip(),
            "command": str(item.get("command") or witness_script).strip(),
            "red_log": "-",
            "mutation": "-",
            "require": str(item.get("require") or "-").strip() or "-",
            "forbid": str(item.get("forbid") or "-").strip() or "-",
        })

    if not contracts_out:
        contracts_out.append({
            "id": "C1",
            "kind": "MUST",
            "title": "模型绑定与签核一致性",
            "when": "编译选定目标生成执行计划",
            "then": "签核摘要覆盖基线、增量及高层决策且无未解决冲突",
            "witness": "test",
            "leaf": first_leaf_id,
            "test": "symptom_witness",
            "command": witness_script,
            "red_log": "-",
            "mutation": "-",
            "require": "-",
            "forbid": "-",
        })
    return contracts_out


def _compile_design_brief(
    change_name: str,
    why_text: str,
    modules: list[dict],
    core_logic: dict,
    adrs: list[dict],
    first_leaf_id: str,
) -> dict:
    diagram_ref = "SM-TARGET"
    if core_logic.get("state_machines"):
        diagram_ref = str(core_logic["state_machines"][0]["id"])
    elif core_logic.get("sequences"):
        diagram_ref = str(core_logic["sequences"][0]["id"])

    brief_comps = [
        {
            "id": str(mod["id"]),
            "name": _sanitize_brief_title(str(mod.get("label") or mod["id"]), 28, "目标模块"),
            "responsibility": _sanitize_brief_text(str(mod.get("role") or "承载目标变更"), 140, "承载目标变更"),
            "change": str(mod.get("op") or "keep"),
        }
        for mod in modules[:8]
    ]
    brief_tradeoffs = [
        {
            "adr_id": str(adr["id"]),
            "topic": _sanitize_brief_title(str(adr.get("title") or adr["id"]), 240, "目标取舍"),
            "chosen": _sanitize_brief_text(str(adr.get("decision") or "选定目标"), 240, "选定目标"),
            "rejected": _sanitize_brief_text(
                str((adr.get("rejected_alternatives") or [{}])[0].get("option") or "跳过绑定"),
                240,
                "跳过绑定",
            ),
            "impact": _sanitize_brief_text(str(adr.get("tradeoff") or "变更目标需重新签核"), 240, "变更目标需重新签核"),
        }
        for adr in adrs[:8]
    ]
    return {
        "background_and_goals": {
            "pain_point": _sanitize_brief_text("需要把已确认的持久化模型目标可靠编译为可执行计划。", 180, "需要绑定模型目标"),
            "goal": _sanitize_brief_text(why_text, 180, f"完成变更 {change_name}"),
            "scope_boundary": _sanitize_brief_text("仅编译选定目标并校验阻断条件，不绕过现有签核门禁。", 220, "仅编译选定目标"),
        },
        "conceptual_architecture": {
            "overview": _sanitize_brief_text("先检查协同状态无阻断，再绑定基线与增量生成计划。", 220, "协同校验后编译计划"),
            "components": brief_comps,
            "walkthrough": [
                {
                    "title": "校验协同阻断项",
                    "explanation": _sanitize_brief_text("确认无冲突、无未合入研究、无未决阻塞取舍与过期确认。", 200, "确认无未解决阻断项"),
                },
                {
                    "title": "绑定摘要生成计划",
                    "explanation": _sanitize_brief_text("将基线、增量及高层决策写入计划绑定并保持纯排版免重签。", 200, "生成绑定摘要并输出计划"),
                },
            ],
        },
        "core_algorithms": [
            {
                "id": "ALG-COMPILE",
                "title": "目标绑定与定稿门禁",
                "diagram_ref": diagram_ref,
                "preconditions": _sanitize_brief_text("协同状态就绪且基线版本与选定增量匹配。", 220, "协同就绪且基线匹配"),
                "core_mechanics": [
                    _sanitize_brief_text("通过协同推导阻断未解决冲突与未合入研究。", 220, "阻断未解决冲突"),
                    _sanitize_brief_text("剥离纯排版与时间戳字段后计算增量摘要。", 220, "计算稳定增量摘要"),
                    _sanitize_brief_text("将绑定写入计划语义锁定面，更换目标触发重签。", 220, "绑定写入锁定面"),
                ],
                "invariants": _sanitize_brief_text("未解决冲突不得定稿；旧计划保持原语义摘要。", 240, "旧计划保持原语义摘要"),
                "leaves": [first_leaf_id],
            }
        ],
        "tradeoffs": brief_tradeoffs,
    }


def compile_target_to_plan(
    base_model: dict,
    collab_state: dict,
    *,
    candidate_id: str | None = None,
    candidates: dict[str, dict] | None = None,
    delta: dict | None = None,
    change: str | None = None,
    why: str | None = None,
    witness_script: str = "harness/symptom_witness",
    allow_test_touches: bool = False,
    existing_plan: dict | None = None,
    change_dir: Path | str | None = None,
    root: Path | str | None = None,
) -> dict:
    """将已收敛的协同态与选定候选目标编译为含 model_binding 的 OpenSpec v3 计划。"""
    if not isinstance(base_model, dict):
        raise ValueError("base_model 必须为 dict")
    if not isinstance(collab_state, dict):
        raise ValueError("collab_state 必须为 dict")
    if existing_plan is not None and not isinstance(existing_plan, dict):
        raise ValueError("existing_plan 必须为 dict")

    base_rev = discovery_engine.compute_model_revision(base_model)
    root_path = Path(root).resolve(strict=False) if root is not None else None
    raw_selected = candidate_id if candidate_id is not None else collab_state.get("selected_candidate")
    selected_cid = raw_selected.strip() if isinstance(raw_selected, str) and raw_selected.strip() else None

    effective_candidates: dict[str, dict] = {}
    if isinstance(candidates, dict):
        effective_candidates = copy.deepcopy(candidates)
    elif isinstance(collab_state.get("alternatives"), dict):
        effective_candidates = copy.deepcopy(collab_state["alternatives"])

    # 仅透传调用方显式提供的 candidates，避免覆盖 evaluate_change_readiness 的双源合并与冲突检测
    cands_for_actions = copy.deepcopy(candidates) if isinstance(candidates, dict) else {}

    collab_for_actions = copy.deepcopy(collab_state)
    if selected_cid and not collab_for_actions.get("selected_candidate"):
        collab_for_actions["selected_candidate"] = selected_cid

    readiness = discovery_engine.evaluate_change_readiness(
        base_model,
        collab_for_actions,
        change_dir=change_dir,
        root=root_path,
        candidate_id=selected_cid,
        candidates=cands_for_actions if cands_for_actions else None,
        delta=delta,
        fuse_halted=bool(collab_state.get("fuse_halted", False)),
    )
    actions = readiness
    if isinstance(readiness.get("effective_candidates"), dict):
        effective_candidates = copy.deepcopy(readiness["effective_candidates"])
    if (
        selected_cid is None
        and isinstance(readiness.get("selected_candidate"), str)
        and readiness["selected_candidate"].strip()
    ):
        selected_cid = readiness["selected_candidate"].strip()
    blockers = _collect_blockers(actions)
    if blockers or actions.get("ready_to_compile") is not True:
        raise PlanCompilationBlockedError(
            f"计划编译受阻: {actions.get('summary') or actions.get('state')}",
            blockers=blockers,
            actions=actions,
        )

    change_name = str(
        change
        or (delta.get("change") if isinstance(delta, dict) else "")
        or collab_state.get("change")
        or (base_model.get("manifest") or {}).get("project")
        or "model-change"
    ).strip()

    target_delta: dict
    cand_res: dict | None = None
    if isinstance(delta, dict):
        target_delta = copy.deepcopy(delta)
        if not selected_cid:
            selected_cid = str(target_delta.get("candidate_id") or "").strip() or "direct-delta"
    elif selected_cid is not None:
        if selected_cid not in effective_candidates:
            raise ValueError(f"未找到选定候选: {selected_cid}")
        entry = effective_candidates[selected_cid]
        if not isinstance(entry, dict):
            raise ValueError(f"候选 {selected_cid} 必须为 dict")
        if isinstance(entry.get("delta"), dict):
            target_delta = copy.deepcopy(entry["delta"])
        elif isinstance(entry.get("operations"), list):
            target_delta = copy.deepcopy(entry)
        elif isinstance(entry.get("model"), dict) and isinstance(entry.get("diff"), dict):
            cand_res = {
                "candidate_id": selected_cid,
                "base_revision": str(entry.get("base_revision") or base_rev),
                "candidate_revision": str(
                    entry.get("candidate_revision")
                    or discovery_engine.compute_model_revision(entry["model"])
                ),
                "model": copy.deepcopy(entry["model"]),
                "diff": copy.deepcopy(entry["diff"]),
                "impact": copy.deepcopy(entry.get("impact") or {}),
            }
            target_delta = _synthetic_delta_from_diff(entry["diff"], selected_cid, base_rev, change_name)
        else:
            raise ValueError(f"候选 {selected_cid} 缺少 delta/operations 或已物化 model+diff")
    elif len(effective_candidates) == 1:
        selected_cid = next(iter(effective_candidates.keys()))
        entry = effective_candidates[selected_cid]
        if isinstance(entry, dict) and isinstance(entry.get("delta"), dict):
            target_delta = copy.deepcopy(entry["delta"])
        elif isinstance(entry, dict) and isinstance(entry.get("operations"), list):
            target_delta = copy.deepcopy(entry)
        else:
            target_delta = {
                "schema_version": discovery_engine.DELTA_SCHEMA_VERSION,
                "base_revision": base_rev,
                "candidate_id": selected_cid,
                "change": change_name,
                "operations": [],
            }
    else:
        target_delta = {
            "schema_version": discovery_engine.DELTA_SCHEMA_VERSION,
            "base_revision": base_rev,
            "change": change_name,
            "operations": [],
        }

    target_delta.setdefault("schema_version", discovery_engine.DELTA_SCHEMA_VERSION)
    target_delta.setdefault("base_revision", base_rev)
    target_delta.setdefault("change", change_name)
    if selected_cid:
        target_delta.setdefault("candidate_id", selected_cid)

    if cand_res is None:
        try:
            cand_res = discovery_engine.create_candidate(
                base_model,
                target_delta,
                candidate_id=selected_cid,
                root=root_path,
                strict_base_revision=True,
            )
        except (discovery_engine.StaleBaseRevisionError, discovery_engine.DeltaConflictError) as exc:
            raise PlanCompilationBlockedError(
                f"计划编译受阻: {exc}",
                blockers=[{"kind": "conflict", "code": getattr(exc, "code", "delta_error"), "detail": str(exc)}],
                actions=actions,
            ) from exc

    target_model = cand_res["model"]
    target_revision = str(cand_res["candidate_revision"])
    diff = cand_res.get("diff") if isinstance(cand_res.get("diff"), dict) else {}

    clean_delta = _strip_presentation_keys(target_delta)
    high_level_decisions = _extract_high_level_decisions(collab_state, target_model)
    confirmed_targets = _extract_confirmed_targets(collab_state)
    model_binding = normalize_model_binding({
        "schema_version": MODEL_BINDING_SCHEMA_VERSION,
        "base_revision": base_rev,
        "selected_candidate": selected_cid,
        "target_revision": target_revision,
        "delta_digest": compute_delta_digest(clean_delta),
        "model_delta": clean_delta,
        "high_level_decisions": high_level_decisions,
        "confirmed_targets": confirmed_targets,
    })

    why_text = str(
        why
        or (target_model.get("overview") or {}).get("goal")
        or (target_model.get("overview") or {}).get("summary")
        or f"依据已确认目标 {selected_cid or target_revision[:8]} 编译执行计划。"
    ).strip()

    if existing_plan is not None:
        compiled = copy.deepcopy(existing_plan)
        compiled.setdefault("schema_version", 3)
        if change is not None:
            compiled["change"] = change_name
        if why is not None:
            compiled["why"] = why_text
        compiled["model_binding"] = model_binding
        return normalize_plan(compiled)

    user_quotes: list[dict] = []
    for item in collab_state.get("contributions") or []:
        if isinstance(item, dict) and _is_nonempty_str(item.get("raw_quote")):
            user_quotes.append({"id": f"S{len(user_quotes) + 1}", "quote": str(item["raw_quote"])})
    if not user_quotes:
        user_quotes.append({"id": "S1", "quote": why_text})

    domains_out, all_leaf_ids, first_leaf_id, comp_to_leaf = _compile_domains_and_leaves(
        target_model, witness_script, bool(allow_test_touches), root_path
    )
    arch_out = _compile_architecture(target_model, diff, comp_to_leaf, first_leaf_id)
    core_logic_out = _compile_core_logic(target_model, first_leaf_id, arch_out["modules"])
    adrs_out = _compile_adrs(collab_state, target_model, why_text, first_leaf_id)
    contracts_out = _compile_contracts(target_model, witness_script, first_leaf_id, all_leaf_ids)
    brief_out = _compile_design_brief(change_name, why_text, arch_out["modules"], core_logic_out, adrs_out, first_leaf_id)

    compiled = {
        "schema_version": 3,
        "change": change_name,
        "why": why_text,
        "allow_test_touches": bool(allow_test_touches),
        "expected_breaks": [],
        "symptom": {
            "user_quotes": user_quotes,
            "witness_script": witness_script,
            "anchor_test": {
                "command": witness_script,
                "test_cases": ["symptom_witness"],
                "red_log": "acceptance/red/symptom.log",
            },
            "must_answer_no": {
                "question": "是否允许绕过已确认的模型目标或未解决冲突直接定稿？",
                "answer": "不会。仅在协同无阻断且摘要校验通过后定稿执行。",
            },
        },
        "adrs": adrs_out,
        "domains": domains_out,
        "contracts": contracts_out,
        "architecture": arch_out,
        "core_logic": core_logic_out,
        "design_brief": brief_out,
        "model_binding": model_binding,
    }
    return normalize_plan(compiled)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="plan_ir.py", description="结构化计划解析与校验")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "hash"):
        p = sub.add_parser(name)
        p.add_argument("target", help="变更目录或 plan.json/plan.yaml 路径")
        p.add_argument("--repo", default=None, help="仓库根目录")

    args = parser.parse_args(argv)
    target_path = Path(args.target)
    try:
        plan = load_plan(target_path)
    except (FileNotFoundError, ValueError, ImportError, json.JSONDecodeError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 2

    if args.cmd == "hash":
        print(semantic_hash(plan))
        return 0

    change_dir = str(target_path if target_path.is_dir() else target_path.parent)
    rc, lines = validate_plan(plan, repo_root=args.repo, change_dir=change_dir)
    print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
