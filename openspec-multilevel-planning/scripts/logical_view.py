#!/usr/bin/env python3
"""基于 Archify 一等硬依赖的一页式证据控制台原子编译器（logical_view）。

依赖边界：仅导入 Python 标准库、plan_ir、model_projection 与 verdict；不反向导入 project_model、model_delta、discovery_engine、model_fold、ephemeral_engine 或 osmp。
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import html
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote as _url_quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import model_projection  # noqa: E402
import plan_ir  # noqa: E402
from verdict import fail, ok  # noqa: E402

_DISPLAY_TEXT_SUBS = (
    ("owner=", "owner: "),
    ("derived_from=", "derived_from: "),
    ("invalidated_by=", "invalidated_by: "),
    ("rebuilt_by=", "rebuilt_by: "),
    ("failure_post(disk=", "failure_post(disk: "),
    ("bash scripts/validate.sh osmp sign openspec/changes/", "osmp sign <change-dir>"),
)

_ARCHIFY_RESERVED_IDS = frozenset({
    "answer",
    "board",
    "diagram-dialog",
    "diagram-dialog-title",
    "toast",
    "archify-explainer-prepared",
    "colophon-star-tip",
})

_DEFAULT_CACHE_DIR_NAME = "osmp-archify-cache-v1"
_FALLBACK_ARCHIFY_VERSION = "v3.4.0"
_SNIPPET_CHUNK_LIMIT = 17500
_SHORT_TEXT_LIMIT = 460
_BANNED_ANSWER_WORDS = ("SAFE", "LOW RISK", "MERGEABLE", "NO IMPACT", "VERIFIED PR")
_OP_BADGE_META = {
    "add": ("op-add", "+ ADD"),
    "modify": ("op-modify", "~ MOD"),
    "remove": ("op-remove", "- DEL"),
    "keep": ("op-keep", "KEEP"),
}
_NODE_CANDIDATES = (
    "/opt/homebrew/opt/node@24/bin/node",
    "/opt/homebrew/opt/node@22/bin/node",
    "/opt/homebrew/opt/node@20/bin/node",
)
_ARCHIFY_MJS_CANDIDATES = (
    "~/.qoder/skills/archify/bin/archify.mjs",
    "~/.agents/skills/archify/bin/archify.mjs",
    "~/.claude/skills/archify/bin/archify.mjs",
    "~/.codex/skills/archify/bin/archify.mjs",
)
_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF]")
_PANEL_SECTION_RE = re.compile(
    r'(<section\b[^>]*\bid="([a-zA-Z][a-zA-Z0-9_-]*)"[^>]*>)',
)
_UNIT_CONTAINER_RE = re.compile(r'<(?:section|tr)\b[^>]*\bdata-unit-id="([^"]+)"', re.IGNORECASE)
_UNIT_CHECKBOX_RE = re.compile(r'<input\b[^>]*\btype="checkbox"[^>]*\bdata-unit-id="([^"]+)"')
_HIDDEN_BLOCK_RE = re.compile(r"<(script|style|dialog)\b[^>]*>[\s\S]*?</\1>", re.IGNORECASE)
_ANSWER_SECTION_RE = re.compile(r'(<section\b[^>]*\bid="answer"[^>]*>)')
_TRADEOFFS_PANEL_ID = "panel-tradeoffs-impact"
_STAGE_B_GUIDE_PANEL_ID = "stage-b-impact-guide"
_STAGE_B_TABLE_PANEL_ID = "stage-b-decision-table"
_STAGE_B_LAW_KINDS = ("type_or_visibility", "entry_assertion", "topology_rule")
_STAGE_B_DEFAULT_WAIVE_REASON = "确认该行为变化符合设计预期，予以放行"
_STAGE_B_CALL_CHAIN_RE = re.compile(
    r"[A-Za-z_][A-Za-z0-9_./-]*(?:::[A-Za-z_][A-Za-z0-9_]*)+"
    r"(?:\s*(?:->|=>|→)\s*[A-Za-z_][A-Za-z0-9_./-]*(?:::[A-Za-z_][A-Za-z0-9_]*)*)*"
)
_STAGE_B_ARROW_IDENT_RE = re.compile(
    r"[A-Za-z0-9_.:/-]+\s*(?:->|=>|→)\s*[A-Za-z0-9_.:/-]+(?:\s*(?:->|=>|→)\s*[A-Za-z0-9_.:/-]+)*"
)
_STAGE_B_PATH_LINE_RE = re.compile(
    r"(?<![A-Za-z0-9_])[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+(?::\d+(?:-\d+)?)?(?![A-Za-z0-9_])"
)
_STAGE_B_EXT_LINE_RE = re.compile(
    r"(?<![A-Za-z0-9_])[A-Za-z0-9_.-]+\.(?:py|ts|tsx|js|mjs|go|rs|java|sh|json|yaml|yml|toml|md|txt|sql|tsv|csv)(?::\d+(?:-\d+)?)?(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_STAGE_B_DOTFILE_RE = re.compile(
    r"(?<![A-Za-z0-9_])\.[a-z][a-z0-9_.-]*(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_STAGE_B_ENUM_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[A-Z][A-Z0-9]*_[A-Z0-9_]+|INVARIANT_DRIFT|UNDECLARED_BLAST|STATE_FAULT_SEQ|SURVIVING_MUTANT|ORPHAN_SYMBOL|BOUNDARY_MISS)(?![A-Za-z0-9_])"
)
_STAGE_B_TREE_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:Tree_base|tree-base|Tree_cand|tree-cand)(?:\s*[（(]\s*St(?:\+1)?\s*[）)])?(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_STAGE_B_CE_ID_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:CE|HB|CX)-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?![A-Za-z0-9_])"
)
_STAGE_B_KV_PREFIX_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:declared_surface|touched_files|changed_files|blast_radius|call_chain|stack_trace|repro_input|file|path|line|symbol|code|kind)\s*[:=]\s*[^；;。！？\n]*",
    re.IGNORECASE,
)
_STAGE_B_LINE_NO_RE = re.compile(r":\d+(?:-\d+)?\b")
_STAGE_B_SCALAR_VAL_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$|^(?:true|false|null|none|ok|mismatch)$", re.IGNORECASE)
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_OP_ZH_LABELS = {
    "add": "新增",
    "modify": "调整",
    "remove": "移除",
    "keep": "关联模块",
}
_NODE_MAJOR_RE = re.compile(r"^v?(\d+)")
_INLINE_SPECIAL_RE = re.compile(r"([\\`*])|(~~)|(!\[)|(<(?=/??[A-Za-z]|!--))|(\]\()")
_RULE_CODE_PAREN_RE = re.compile(
    r"[（(]\s*(?:plan|osmp|view|leaf|arch|claim|runner|antipattern):[^）)]+[）)]"
)
_ALL_CAPS_TRANSITION_RE = re.compile(
    r"\b[A-Z][A-Z0-9_]{2,}(?:\s*(?:->|→|=>)\s*[A-Z][A-Z0-9_]{2,})+\b"
)
_TRI_STATE_CLAUSE_RE = re.compile(
    r"(?:磁盘|内存|重试)\s*[:：]\s*[^；;。！？\n]*[；;。]?"
)


def _strip_main_viewport_noise(text: str, *, strip_transitions: bool = True) -> str:
    """剔除主视口禁止回漏的规则码括号、三态矩阵与大写状态转移箭头。"""
    cleaned = _RULE_CODE_PAREN_RE.sub("", text)
    if strip_transitions:
        cleaned = _TRI_STATE_CLAUSE_RE.sub("", cleaned)
        cleaned = _ALL_CAPS_TRANSITION_RE.sub("状态流转", cleaned)
    return " ".join(cleaned.split()).strip(" ；;，,、：:")


def _escape_inline_md(text: str) -> str:
    """将纯文本中的 inline 语法触发符转义，渲染后还原为字面原文。"""
    def _repl(match: re.Match) -> str:
        tok = match.group(0)
        if tok == "~~":
            return "\\~\\~"
        if tok == "![":
            return "\\!["
        if tok == "](":
            return "\\]("
        return "\\" + tok
    return _INLINE_SPECIAL_RE.sub(_repl, text)


def _sanitize_display_text(text) -> str:
    raw = str(text if text is not None else "")
    for old, new in _DISPLAY_TEXT_SUBS:
        if old in raw:
            raw = raw.replace(old, new)
    return _EMOJI_RE.sub("", raw)


def _strip_banned_answer_words(text: str) -> str:
    out = _sanitize_display_text(text)
    for word in _BANNED_ANSWER_WORDS:
        out = re.sub(rf"\b{re.escape(word)}\b", "", out, flags=re.IGNORECASE)
    return re.sub(r"\s{2,}", " ", out).strip()


def _esc(text) -> str:
    return html.escape(str(text if text is not None else ""), quote=True)


def _esc_disp(text) -> str:
    return _esc(_sanitize_display_text(text))


def _clamp_short(text: str, fallback: str = "-") -> str:
    clean = " ".join(_sanitize_display_text(text).split())
    if not clean:
        return fallback
    if len(clean) <= _SHORT_TEXT_LIMIT:
        return clean
    return clean[: _SHORT_TEXT_LIMIT - 3] + "..."


def _clean_text(text: str, fallback: str = "-") -> str:
    clean = _sanitize_display_text(text)
    if not clean.strip():
        return fallback
    return _escape_inline_md(clean)


def _sanitize_wo_token(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", text)


def _safe_json_for_script(obj) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class _IdRegistry:
    def __init__(self, reserved: set[str] | frozenset[str] = ()):
        self._used: set[str] = set(reserved)

    def claim(self, raw: str, preferred: str | None = None) -> str:
        base = preferred if preferred else plan_ir.safe_archify_id(raw)
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9_-]*$", base):
            base = plan_ir.safe_archify_id(base)
        if base.startswith("explainer-") or base.startswith("source-") or base in self._used:
            if base.startswith("explainer-") or base.startswith("source-"):
                base = f"osmp_{base}"
            candidate = base
            idx = 2
            while candidate in self._used or candidate.startswith("explainer-") or candidate.startswith("source-"):
                candidate = f"{base[:84]}_{idx}"
                idx += 1
            base = candidate
        self._used.add(base)
        return base


# ---------------------------------------------------------------------------
# 既有公开符号：台账、波次并发合批、锁状态与绝对路径直跑命令
# ---------------------------------------------------------------------------

def proven_leaves_of(change_dir) -> set:
    try:
        import leaf as _leaf
        rows = _leaf.read_ledger(str(change_dir))
    except (ImportError, ModuleNotFoundError):
        rows = []
        ledger_path = os.path.join(str(change_dir), "acceptance", "ledger.tsv")
        if os.path.isfile(ledger_path):
            with open(ledger_path, encoding="utf-8") as handle:
                for raw in handle:
                    cells = raw.rstrip("\n").split("\t")
                    if len(cells) >= 6 and cells[0] != "time":
                        rows.append(cells)
    latest = {}
    for cells in rows:
        if len(cells) >= 6:
            latest[(cells[1].strip(), cells[2].strip())] = cells[5].strip()
    proven = {f"{dom}#{lid}" for (dom, lid), code in latest.items() if code == "0"}

    proven_dir = Path(change_dir) / ".osmp" / "proven"
    if proven_dir.is_dir():
        for pfile in sorted(proven_dir.glob("*.json")):
            try:
                data = json.loads(pfile.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and isinstance(data.get("leaves"), list):
                for fid in data["leaves"]:
                    if isinstance(fid, str) and fid.strip():
                        proven.add(fid.strip())
    return proven


def _leaf_weight(obj: dict) -> float:
    raw = obj.get("weight", 1.0) if isinstance(obj, dict) else 1.0
    if isinstance(raw, bool):
        return 1.0
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return 1.0
    return val if val > 0 else 1.0


def _all_leaf_records(plan: dict) -> tuple:
    graph = plan_ir.leaf_graph(plan)
    memo = {}

    def wave_of(fid: str) -> int:
        if fid in memo:
            return memo[fid]
        prereqs = graph.get(fid, set())
        val = 1 if not prereqs else 1 + max(wave_of(p) for p in prereqs)
        memo[fid] = val
        return val

    records = []
    by_id = {}
    for dom in plan["domains"]:
        for lf in dom["leaves"]:
            fid = f"{dom['id']}#{lf['id']}"
            rec = {
                "full_id": fid,
                "domain_id": dom["id"],
                "milestone": dom.get("milestone") or dom.get("responsibility") or dom["id"],
                "leaf_id": lf["id"],
                "goal": lf.get("goal", ""),
                "symptom_ids": list(lf.get("symptom_ids") or ()),
                "touches": list(lf.get("touches") or ()),
                "verify": lf.get("verify", ""),
                "anchors": dict(lf.get("anchors") or {"pos": [], "neg": [], "consumer": ""}),
                "prereqs": sorted(graph.get(fid, set())),
                "wave": wave_of(fid),
                "weight": _leaf_weight(lf),
            }
            records.append(rec)
            by_id[fid] = rec
    return records, by_id, graph


def normalize_touch(path: str) -> str:
    norm = path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.rstrip("/")


def touches_overlap(a: str, b: str) -> bool:
    """与交单白名单同义：目录条目覆盖其下全部文件，祖先目录与其内文件视为相交。"""
    na, nb = normalize_touch(a), normalize_touch(b)
    return na == nb or na.startswith(nb + "/") or nb.startswith(na + "/")


def group_touch_components(leaf_records: list, proven_set=None) -> list:
    """对一组候选叶按 touches 相交（含目录祖先覆盖）计算无向连通分量，生成写面互斥的确定性原子工单。"""
    proven = set(proven_set or ())
    n = len(leaf_records)
    visited = [False] * n
    orders = []

    for i in range(n):
        if visited[i]:
            continue
        comp_indices = []
        queue = [i]
        visited[i] = True
        while queue:
            cur = queue.pop(0)
            comp_indices.append(cur)
            cur_touches = leaf_records[cur]["touches"]
            for j in range(n):
                if not visited[j] and any(
                    touches_overlap(a, b) for a in cur_touches for b in leaf_records[j]["touches"]
                ):
                    visited[j] = True
                    queue.append(j)
        comp_indices.sort()
        members = [leaf_records[idx] for idx in comp_indices]
        fids = [m["full_id"] for m in members]
        wo_id = "WO-" + "-".join(_sanitize_wo_token(fid) for fid in fids)

        touch_counts = {}
        ordered_touches = []
        for m in members:
            for t in m["touches"]:
                touch_counts[t] = touch_counts.get(t, 0) + 1
                if t not in ordered_touches:
                    ordered_touches.append(t)
        shared = [t for t in ordered_touches if touch_counts[t] > 1]
        done_count = sum(1 for fid in fids if fid in proven)
        if done_count == len(fids):
            status = "done"
        elif done_count > 0:
            status = "partial"
        else:
            status = "pending"

        total_w = round(sum(_leaf_weight(m) for m in members), 3)
        orders.append({
            "wo_id": wo_id,
            "wave": max(m["wave"] for m in members),
            "leaves": fids,
            "leaf_details": members,
            "touches": ordered_touches,
            "shared_touches": shared,
            "merged": len(members) > 1,
            "status": status,
            "weight": total_w,
            "batch_reason": "touch_overlap" if len(members) > 1 else "atomic",
        })
    return orders


def _wo_weight(wo: dict) -> float:
    if isinstance(wo, dict) and "weight" in wo and not isinstance(wo.get("weight"), bool):
        try:
            val = float(wo["weight"])
            if val > 0:
                return val
        except (TypeError, ValueError):
            pass
    details = (wo.get("leaf_details") or []) if isinstance(wo, dict) else []
    if details:
        return round(sum(_leaf_weight(m) for m in details), 3)
    leaves = (wo.get("leaves") or []) if isinstance(wo, dict) else []
    return float(max(1, len(leaves)))


def _merge_wo_group(group: list) -> dict:
    if len(group) == 1:
        wo = dict(group[0])
        wo["weight"] = round(_wo_weight(wo), 3)
        if "batch_reason" not in wo:
            wo["batch_reason"] = (
                "touch_overlap" if (wo.get("shared_touches") or wo.get("merged")) else "atomic"
            )
        return wo

    members = []
    seen_fids = set()
    for wo in group:
        details = wo.get("leaf_details") or []
        if details:
            for m in details:
                fid = m["full_id"]
                if fid not in seen_fids:
                    seen_fids.add(fid)
                    members.append(m)
        else:
            leaves = wo.get("leaves") or []
            per_w = round(_wo_weight(wo) / max(1, len(leaves)), 3)
            for fid in leaves:
                if fid not in seen_fids:
                    seen_fids.add(fid)
                    members.append({
                        "full_id": fid,
                        "touches": list(wo.get("touches") or []),
                        "wave": wo.get("wave", 1),
                        "weight": per_w,
                        "prereqs": [],
                    })

    fids = [m["full_id"] for m in members]
    wo_id = "WO-" + "-".join(_sanitize_wo_token(fid) for fid in fids)

    touch_counts = {}
    ordered_touches = []
    for m in members:
        for t in (m.get("touches") or []):
            touch_counts[t] = touch_counts.get(t, 0) + 1
            if t not in ordered_touches:
                ordered_touches.append(t)
    if not ordered_touches:
        for wo in group:
            for t in (wo.get("touches") or []):
                touch_counts[t] = touch_counts.get(t, 0) + 1
                if t not in ordered_touches:
                    ordered_touches.append(t)
    shared = [t for t in ordered_touches if touch_counts[t] > 1]
    sum_w = round(sum(_wo_weight(wo) for wo in group), 3)
    wave_val = max((wo.get("wave", 1) for wo in group), default=1)
    status_val = group[0].get("status", "pending")
    return {
        "wo_id": wo_id,
        "wave": wave_val,
        "leaves": fids,
        "leaf_details": members,
        "touches": ordered_touches,
        "shared_touches": shared,
        "merged": len(fids) > 1,
        "status": status_val,
        "weight": sum_w,
        "batch_reason": "touch_overlap" if shared else "concurrency_min_weight",
    }


def batch_by_wave_concurrency(
    orders: list,
    min_batch_weight: float = 1.0,
    min_parallel_floor: int = 3,
) -> list:
    """除物理写面重叠外，仅依据单波并发下限与单单最小负载阈值对轻量 pending 工单做确定性合单。"""
    if not orders:
        return []
    min_w = float(min_batch_weight) if (not isinstance(min_batch_weight, bool) and min_batch_weight > 0) else 1.0
    floor = max(1, int(min_parallel_floor))
    eps = 1e-9

    non_pending = []
    full_orders = []
    tiny_orders = []
    for orig_idx, wo in enumerate(orders):
        w = _wo_weight(wo)
        st = wo.get("status", "pending")
        if st != "pending":
            non_pending.append((orig_idx, _merge_wo_group([wo])))
        elif w >= min_w - eps:
            full_orders.append((orig_idx, _merge_wo_group([wo])))
        else:
            tiny_orders.append((orig_idx, wo, w))

    if len(tiny_orders) <= 1:
        packed_tiny = [(idx, _merge_wo_group([wo])) for idx, wo, _ in tiny_orders]
    else:
        total_clusters = len(full_orders) + len(tiny_orders)
        total_tiny_w = sum(w for _, _, w in tiny_orders)

        if total_clusters < floor:
            if total_tiny_w <= 1.5 * min_w + eps:
                target_bins = 1
            else:
                target_bins = max(1, min(len(tiny_orders), int(total_tiny_w / min_w + 0.5)))
        else:
            full_bins = int((total_tiny_w + eps) // min_w)
            if total_tiny_w >= floor * min_w - eps:
                target_bins = max(floor, full_bins)
            elif len(full_orders) + max(1, full_bins) >= floor:
                target_bins = max(1, full_bins)
            elif total_tiny_w > 1.5 * min_w + eps:
                target_bins = max(1, int(total_tiny_w / min_w + 0.5))
            else:
                target_bins = 1
            target_bins = min(len(tiny_orders), max(1, target_bins))

        sorted_tiny = sorted(
            tiny_orders,
            key=lambda item: (-item[2], str(item[1].get("wo_id", "")), item[0]),
        )
        bins = [[] for _ in range(target_bins)]
        bin_weights = [0.0] * target_bins
        for item in sorted_tiny:
            best_b = min(range(target_bins), key=lambda b: (bin_weights[b], len(bins[b]), b))
            bins[best_b].append(item)
            bin_weights[best_b] += item[2]

        packed_tiny = []
        for b_items in bins:
            if not b_items:
                continue
            b_items.sort(key=lambda item: item[0])
            packed_tiny.append((b_items[0][0], _merge_wo_group([it[1] for it in b_items])))

    combined = non_pending + full_orders + packed_tiny
    combined.sort(key=lambda pair: pair[0])
    return [wo for _, wo in combined]


def _is_v3_plan(plan: dict) -> bool:
    if not isinstance(plan, dict):
        return False
    sv = plan.get("schema_version")
    if sv in (3, "3", "v3"):
        return True
    return "expected_breaks" in plan or "concurrency" in plan


def _concurrency_cfg(plan: dict) -> tuple:
    cfg = plan.get("concurrency") if isinstance(plan.get("concurrency"), dict) else {}
    raw_w = cfg.get("min_batch_weight", 1.0)
    raw_f = cfg.get("min_parallel_floor", 3)
    try:
        min_w = float(raw_w) if not isinstance(raw_w, bool) else 1.0
    except (TypeError, ValueError):
        min_w = 1.0
    if min_w <= 0:
        min_w = 1.0
    try:
        min_f = int(raw_f) if not isinstance(raw_f, bool) else 3
    except (TypeError, ValueError):
        min_f = 3
    if min_f < 1:
        min_f = 1
    return min_w, min_f


def compute_work_orders(plan: dict, proven_set=None) -> list:
    """按拓扑波次 + 波内 touches 连通分量（v3 自动叠加并发合单）计算完整逻辑里程碑工单 DAG。"""
    proven = set(proven_set or ())
    records, _, _ = _all_leaf_records(plan)
    by_wave = {}
    for rec in records:
        by_wave.setdefault(rec["wave"], []).append(rec)

    use_v3_batch = _is_v3_plan(plan)
    min_w, min_f = _concurrency_cfg(plan)

    all_orders = []
    leaf_to_wo = {}
    for w in sorted(by_wave):
        w_orders = group_touch_components(by_wave[w], proven_set=proven)
        if use_v3_batch:
            w_orders = batch_by_wave_concurrency(
                w_orders,
                min_batch_weight=min_w,
                min_parallel_floor=min_f,
            )
        for wo in w_orders:
            wo["wave"] = w
            for fid in wo["leaves"]:
                leaf_to_wo[fid] = wo["wo_id"]
        all_orders.extend(w_orders)

    for wo in all_orders:
        dep_wos = []
        for m in wo["leaf_details"]:
            for pre in m["prereqs"]:
                pwo = leaf_to_wo.get(pre)
                if pwo and pwo != wo["wo_id"] and pwo not in dep_wos:
                    dep_wos.append(pwo)
        wo["depends_on_wos"] = dep_wos
    return all_orders


def ready_work_orders(plan: dict, proven_set=None) -> list:
    """在当前未完成且前置全部已证的就绪叶集合上，按 touches 连通分量（v3 叠加并发合单）求当轮可并发工单集。"""
    proven = set(proven_set or ())
    records, _, graph = _all_leaf_records(plan)
    ready = [
        rec for rec in records
        if rec["full_id"] not in proven and graph.get(rec["full_id"], set()).issubset(proven)
    ]
    orders = group_touch_components(ready, proven_set=proven)
    if _is_v3_plan(plan):
        min_w, min_f = _concurrency_cfg(plan)
        orders = batch_by_wave_concurrency(
            orders,
            min_batch_weight=min_w,
            min_parallel_floor=min_f,
        )
    return orders


def lock_status_of(change_dir, plan=None) -> dict:
    cdir = Path(change_dir).resolve()
    plan = plan or plan_ir.load_plan(str(cdir))
    current_sha = plan_ir.semantic_hash(plan)
    current_arch_sha = plan_ir.architectural_hash(plan)
    current_ack = plan_ir.review_ack_digest(plan)
    lock_file = cdir / ".osmp" / "plan.lock.json"
    if not lock_file.is_file():
        return {
            "status": "UNSIGNED",
            "current_sha256": current_sha,
            "locked_sha256": "",
            "current_ack_digest": current_ack,
            "locked_ack_digest": "",
            "signed_at": "",
            "base_commit": "",
            "architectural_sha256": current_arch_sha,
            "locked_architectural_sha256": "",
            "architecture_unchanged": False,
            "leaf_amendment_eligible": False,
        }
    try:
        lock = json.loads(lock_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {
            "status": "DRIFTED",
            "current_sha256": current_sha,
            "locked_sha256": "corrupted",
            "current_ack_digest": current_ack,
            "locked_ack_digest": "",
            "signed_at": "",
            "base_commit": "",
            "architectural_sha256": current_arch_sha,
            "locked_architectural_sha256": "",
            "architecture_unchanged": False,
            "leaf_amendment_eligible": False,
        }
    locked_sha = str(lock.get("semantic_sha256", ""))
    locked_arch_sha = str(lock.get("architectural_sha256", ""))
    locked_ack = str(lock.get("ack_digest", ""))
    is_valid = (
        locked_sha == current_sha
        and bool(locked_ack)
        and locked_ack == current_ack
    )
    status = "SIGNED" if is_valid else "DRIFTED"
    arch_matches_lock = bool(locked_arch_sha) and locked_arch_sha == current_arch_sha
    architecture_unchanged = is_valid or arch_matches_lock
    leaf_amendment_eligible = status == "DRIFTED" and arch_matches_lock
    return {
        "status": status,
        "current_sha256": current_sha,
        "locked_sha256": locked_sha,
        "current_ack_digest": current_ack,
        "locked_ack_digest": locked_ack,
        "signed_at": str(lock.get("signed_at", "")),
        "base_commit": str(lock.get("base_commit", "")),
        "architectural_sha256": current_arch_sha,
        "locked_architectural_sha256": locked_arch_sha,
        "architecture_unchanged": architecture_unchanged,
        "leaf_amendment_eligible": leaf_amendment_eligible,
    }


def build_cli_commands(change_dir, sha: str, ack_token: str) -> dict:
    """构造绑定真实 validate.sh 与 change_dir 绝对路径且经 shlex 安全转义的直跑命令集合。"""
    validate_sh_abs = str((Path(__file__).resolve().parent / "validate.sh").resolve())
    change_abs = str(Path(change_dir).resolve())
    q_sh = shlex.quote(validate_sh_abs)
    q_dir = shlex.quote(change_abs)
    q_sha = shlex.quote(str(sha))
    q_ack = shlex.quote(str(ack_token))
    return {
        "validate_sh": validate_sh_abs,
        "change_dir": change_abs,
        "review_cmd": f"bash {q_sh} osmp review {q_dir}",
        "sign_cmd": f"bash {q_sh} osmp sign {q_dir} --sha256 {q_sha} --ack {q_ack}",
        "step_cmd": f"bash {q_sh} osmp step {q_dir}",
        "rule_cmd_prefix": f"bash {q_sh} osmp rule {q_dir} --rulings-json ",
        "feedback_cmd_prefix": f"bash {q_sh} osmp feedback {q_dir} --feedback-json ",
    }


# ---------------------------------------------------------------------------
# Archify CLI 解析与内容寻址缓存
# ---------------------------------------------------------------------------

def _node_major_version(node_bin: str) -> int | None:
    try:
        proc = subprocess.run(
            [node_bin, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    match = _NODE_MAJOR_RE.match(proc.stdout.strip())
    if not match:
        return None
    return int(match.group(1))


def _resolve_node_bin() -> tuple[str | None, str]:
    candidates: list[str] = []
    env_node = os.environ.get("OSMP_NODE_BIN", "").strip()
    if env_node:
        candidates.append(env_node)
    candidates.extend(_NODE_CANDIDATES)
    which_node = shutil.which("node")
    if which_node:
        candidates.append(which_node)
    candidates.append("/usr/local/bin/node")

    seen: set[str] = set()
    last_reason = "未找到可用 Node>=18"
    for raw in candidates:
        if not raw or raw in seen:
            continue
        seen.add(raw)
        if not (os.path.isfile(raw) and os.access(raw, os.X_OK)):
            continue
        major = _node_major_version(raw)
        if major is not None and major >= 18:
            return raw, ""
        last_reason = f"Node 版本不满足 >=18: {raw} (major={major})"
    return None, last_reason


def resolve_archify_cli() -> tuple[list[str] | None, str]:
    """解析 archify 可执行命令向量。设置 OSMP_ARCHIFY_BIN 时仅校验该路径，不回落 PATH。"""
    env_bin = os.environ.get("OSMP_ARCHIFY_BIN", "").strip()
    if env_bin:
        cand = Path(env_bin).expanduser()
        if not cand.is_file():
            return None, f"OSMP_ARCHIFY_BIN 指向文件不存在: {env_bin}"
        if cand.suffix in (".mjs", ".js", ".cjs"):
            node_bin, node_err = _resolve_node_bin()
            if not node_bin:
                return None, f"OSMP_ARCHIFY_BIN 需要健康 Node>=18: {node_err}"
            return [node_bin, str(cand.resolve())], ""
        if not os.access(str(cand), os.X_OK):
            return None, f"OSMP_ARCHIFY_BIN 不可执行: {env_bin}"
        return [str(cand.resolve())], ""

    which_archify = shutil.which("archify")
    if which_archify and os.access(which_archify, os.X_OK):
        return [which_archify], ""

    node_bin, node_err = _resolve_node_bin()
    if not node_bin:
        return None, node_err

    for raw_mjs in _ARCHIFY_MJS_CANDIDATES:
        p = Path(raw_mjs).expanduser()
        if p.is_file():
            return [node_bin, str(p.resolve())], ""
    return None, "未找到 archify CLI 或标准技能目录 archify.mjs"


def _archify_version_salt(cli_cmd: list[str]) -> str:
    target = Path(cli_cmd[-1])
    for parent in (target.parent, target.parent.parent):
        pkg = parent / "package.json"
        if pkg.is_file():
            try:
                data = json.loads(pkg.read_text(encoding="utf-8"))
                ver = str(data.get("version") or "").strip()
                if ver:
                    return f"v{ver.lstrip('v')}"
            except (OSError, ValueError):
                continue
    return _FALLBACK_ARCHIFY_VERSION


def _cache_dir() -> Path:
    return Path(tempfile.gettempdir()) / _DEFAULT_CACHE_DIR_NAME


def _cache_enabled() -> bool:
    return os.environ.get("OSMP_ARCHIFY_NO_CACHE", "").strip() != "1"


def _archify_env() -> dict[str, str]:
    env = dict(os.environ)
    env["ARCHIFY_UPDATE_CHECK_DISABLED"] = "1"
    env["ARCHIFY_UPDATE_NOTICE_DISABLED"] = "1"
    return env


def _run_archify_cached(
    cli_cmd: list[str],
    version_salt: str,
    kind: str,
    canonical_key_text: str,
    sub_args: list[str],
    out_file: Path,
    *,
    cache_dir_override: Path | None = None,
) -> tuple[bool, str]:
    use_cache = _cache_enabled()
    cache_path: Path | None = None
    if use_cache:
        digest = _sha256_text(f"{version_salt}:{kind}:{canonical_key_text}")
        cdir = Path(cache_dir_override) if cache_dir_override is not None else _cache_dir()
        cache_path = cdir / f"{kind}-{digest}.html"
        if cache_path.is_file():
            try:
                cached_bytes = cache_path.read_bytes()
                if cached_bytes:
                    out_file.write_bytes(cached_bytes)
                    return True, ""
            except OSError:
                pass

    try:
        proc = subprocess.run(
            [*cli_cmd, *sub_args],
            env=_archify_env(),
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"archify 执行异常: {exc}"

    if proc.returncode != 0 or not out_file.is_file():
        diag = (proc.stderr or proc.stdout or "").strip()
        if len(diag) > 1200:
            diag = diag[:1200] + "..."
        return False, diag or f"archify 返回非零退出码 {proc.returncode}"

    if use_cache and cache_path is not None:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_cache = cache_path.with_name(f".{cache_path.name}.{os.getpid()}.tmp")
            tmp_cache.write_bytes(out_file.read_bytes())
            os.replace(tmp_cache, cache_path)
        except OSError:
            pass
    return True, ""


# ---------------------------------------------------------------------------
# 数据采集：probe / counterexamples / feedback / git diff
# ---------------------------------------------------------------------------

def _load_json_if_exists(path: Path):
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _match_module_by_path(rel_path: str, modules: list) -> str:
    norm = normalize_touch(str(rel_path or ""))
    if not norm:
        return ""
    best_id = ""
    best_len = -1
    for mod in modules:
        if not isinstance(mod, dict) or not mod.get("id"):
            continue
        pref = normalize_touch(str(mod.get("path_prefix", "")))
        if not pref:
            continue
        if norm == pref or norm.startswith(pref + "/"):
            if len(pref) > best_len:
                best_len = len(pref)
                best_id = str(mod["id"])
    return best_id


def _parse_unified_diff(raw_diff: str, modules: list, orders: list) -> list:
    files = []
    cur = None
    cur_hunk = None
    old_no = 0
    new_no = 0
    hunk_re = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$")

    def _finish_file():
        nonlocal cur, cur_hunk
        if cur is not None:
            if cur_hunk is not None:
                cur["hunks"].append(cur_hunk)
                cur_hunk = None
            fpath = cur["path"]
            cur["module_id"] = _match_module_by_path(fpath, modules)
            cur["wo_ids"] = [
                wo["wo_id"]
                for wo in orders
                if any(touches_overlap(t, fpath) for t in (wo.get("touches") or []))
            ]
            files.append(cur)
            cur = None

    for raw_line in raw_diff.splitlines():
        if raw_line.startswith("diff --git "):
            _finish_file()
            parts = raw_line.split(" ")
            b_path = parts[3][2:] if len(parts) >= 4 and parts[3].startswith("b/") else (parts[-1] if parts else "")
            a_path = parts[2][2:] if len(parts) >= 3 and parts[2].startswith("a/") else b_path
            cur = {
                "path": b_path,
                "old_path": a_path,
                "status": "modified",
                "additions": 0,
                "deletions": 0,
                "hunks": [],
                "module_id": "",
                "wo_ids": [],
            }
            continue
        if cur is None:
            continue
        if raw_line.startswith("new file mode "):
            cur["status"] = "added"
        elif raw_line.startswith("deleted file mode "):
            cur["status"] = "deleted"
        elif raw_line.startswith("rename from "):
            cur["status"] = "renamed"
            cur["old_path"] = raw_line[len("rename from "):].strip()
        elif raw_line.startswith("rename to "):
            cur["status"] = "renamed"
            cur["path"] = raw_line[len("rename to "):].strip()
        elif raw_line.startswith("--- "):
            p = raw_line[4:].strip()
            if p.startswith("a/"):
                cur["old_path"] = p[2:]
        elif raw_line.startswith("+++ "):
            p = raw_line[4:].strip()
            if p != "/dev/null" and p.startswith("b/"):
                cur["path"] = p[2:]
        elif raw_line.startswith("@@ "):
            if cur_hunk is not None:
                cur["hunks"].append(cur_hunk)
            m = hunk_re.match(raw_line)
            if m:
                old_no = int(m.group(1))
                new_no = int(m.group(2))
            cur_hunk = {"header": raw_line, "lines": []}
        elif cur_hunk is not None:
            if raw_line.startswith("+"):
                cur["additions"] += 1
                cur_hunk["lines"].append({"type": "add", "old_no": None, "new_no": new_no, "text": raw_line[1:]})
                new_no += 1
            elif raw_line.startswith("-"):
                cur["deletions"] += 1
                cur_hunk["lines"].append({"type": "del", "old_no": old_no, "new_no": None, "text": raw_line[1:]})
                old_no += 1
            elif raw_line.startswith(" "):
                cur_hunk["lines"].append({"type": "ctx", "old_no": old_no, "new_no": new_no, "text": raw_line[1:]})
                old_no += 1
                new_no += 1
            else:
                cur_hunk["lines"].append({"type": "meta", "old_no": None, "new_no": None, "text": raw_line})

    _finish_file()
    return files


def _collect_git_diff(cdir: Path, lock_info: dict, probe_raw, plan: dict, orders: list) -> dict:
    empty = {"available": False, "base_ref": "", "files": [], "total_additions": 0, "total_deletions": 0}
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(cdir),
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return empty
    if top.returncode != 0 or not top.stdout.strip():
        return empty
    repo_root = top.stdout.strip()

    probe_base = probe_raw.get("base_commit", "") if isinstance(probe_raw, dict) else ""
    candidates = [
        (lock_info or {}).get("base_commit", ""),
        probe_base,
        "HEAD",
    ]
    base_ref = ""
    for cand in candidates:
        c_str = str(cand or "").strip()
        if not c_str or c_str == "NONE":
            continue
        try:
            chk = subprocess.run(
                ["git", "rev-parse", "--verify", "--quiet", f"{c_str}^{{commit}}"],
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if chk.returncode == 0:
                base_ref = c_str
                break
        except (OSError, subprocess.SubprocessError):
            continue
    if not base_ref:
        return empty

    try:
        proc = subprocess.run(
            [
                "git",
                "diff",
                "--no-color",
                "-U3",
                base_ref,
                "--",
                ".",
                ":(exclude)**/LOGICAL_PLAN.html",
                ":(exclude)LOGICAL_PLAN.html",
                ":(exclude)**/.osmp/archify/**",
                ":(exclude).osmp/archify/**",
            ],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return empty
    if proc.returncode != 0:
        return empty

    modules = (plan.get("architecture") or {}).get("modules") or []
    files = _parse_unified_diff(proc.stdout or "", modules, orders)
    return {
        "available": True,
        "base_ref": base_ref,
        "files": files,
        "total_additions": sum(f["additions"] for f in files),
        "total_deletions": sum(f["deletions"] for f in files),
    }


def _stringify_val(val) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    return json.dumps(val, ensure_ascii=False, indent=2)


def _load_stage_b(cdir: Path, plan: dict) -> dict:
    cx_path = cdir / ".osmp" / "counterexamples.json"
    raw = _load_json_if_exists(cx_path)
    if not isinstance(raw, dict):
        return {
            "present": False,
            "hard_blocks": [],
            "counterexamples": [],
            "rulings_map": {},
        }

    rulings_raw = _load_json_if_exists(cdir / ".osmp" / "rulings.json")
    rulings_map = {}
    if isinstance(rulings_raw, dict):
        r_list = rulings_raw.get("rulings") if isinstance(rulings_raw.get("rulings"), list) else []
    elif isinstance(rulings_raw, list):
        r_list = rulings_raw
    else:
        r_list = []
    for item in r_list:
        if isinstance(item, dict):
            rid = str(item.get("counterexample_id") or item.get("id") or item.get("cx_id") or "").strip()
            if rid:
                rulings_map[rid] = item

    modules = (plan.get("architecture") or {}).get("modules") or []
    hard_blocks = []
    for idx, hb in enumerate(raw.get("hard_blocks") or []):
        if isinstance(hb, dict):
            fpath = str(hb.get("file") or hb.get("path") or "")
            line_no = hb.get("line")
            loc = str(hb.get("location") or (f"{fpath}:{line_no}" if fpath and line_no else fpath))
            hard_blocks.append({
                "id": str(hb.get("id") or f"HB-{idx + 1}"),
                "code": str(hb.get("code") or hb.get("kind") or "HARD_CALIBRATION_BLOCK"),
                "message": str(hb.get("message") or hb.get("title") or hb.get("reason") or "硬校准阻塞"),
                "file": fpath,
                "location": loc,
                "detail": _stringify_val(hb.get("detail") or hb.get("output") or hb.get("stderr") or hb.get("diff") or ""),
            })
        else:
            hard_blocks.append({
                "id": f"HB-{idx + 1}",
                "code": "HARD_CALIBRATION_BLOCK",
                "message": str(hb),
                "file": "",
                "location": "",
                "detail": "",
            })

    counterexamples = []
    for idx, cx in enumerate(raw.get("counterexamples") or []):
        if not isinstance(cx, dict):
            continue
        cid = str(cx.get("id") or f"CX-{idx + 1}")
        kind = str(cx.get("kind") or "INVARIANT_DRIFT")
        fpath = str(cx.get("file") or cx.get("path") or "")
        line_no = cx.get("line")
        loc = str(cx.get("location") or (f"{fpath}:{line_no}" if fpath and line_no is not None and str(line_no) != "" else fpath))
        mod_id = str(cx.get("module") or cx.get("module_id") or "") or _match_module_by_path(fpath, modules)
        st_id = str(cx.get("state") or cx.get("state_id") or "")
        repro = _stringify_val(
            cx.get("repro_input")
            if cx.get("repro_input") is not None
            else (cx.get("minimal_input") if cx.get("minimal_input") is not None else cx.get("sample_input", cx.get("input", "")))
        )
        mutant_patch = _stringify_val(
            cx.get("mutant_patch") if cx.get("mutant_patch") is not None else cx.get("patch_diff", cx.get("patch", ""))
        )
        st_out = _stringify_val(
            cx.get("baseline_output")
            if cx.get("baseline_output") is not None
            else (cx.get("base_output") if cx.get("base_output") is not None else cx.get("st_output", cx.get("expected")))
        )
        st1_out = _stringify_val(
            cx.get("candidate_output")
            if cx.get("candidate_output") is not None
            else (cx.get("cand_output") if cx.get("cand_output") is not None else cx.get("st1_output", cx.get("actual")))
        )
        escalation = _normalize_stage_b_escalation(cx)
        raw_law_kind = str(cx.get("default_law_kind") or "").strip()
        default_law_kind = raw_law_kind if raw_law_kind in _STAGE_B_LAW_KINDS else "entry_assertion"
        counterexamples.append({
            "id": cid,
            "kind": kind,
            "escalation": escalation,
            "title": str(cx.get("title") or cx.get("summary") or cx.get("message") or f"{kind} @ {loc or cid}"),
            "file": fpath,
            "line": line_no,
            "location": loc,
            "symbol": str(cx.get("symbol") or ""),
            "module_id": mod_id,
            "state_id": st_id,
            "repro_input": repro,
            "mutant_patch": mutant_patch,
            "baseline_output": st_out,
            "candidate_output": st1_out,
            "default_waive_reason": str(cx.get("default_waive_reason") or "").strip(),
            "default_law_kind": default_law_kind,
            "default_law_target": str(cx.get("default_law_target") or "").strip(),
            "existing_ruling": rulings_map.get(cid),
            "raw": cx,
        })

    return {
        "present": True,
        "hard_blocks": hard_blocks,
        "counterexamples": counterexamples,
        "rulings_map": rulings_map,
    }


def _normalize_stage_b_escalation(cx: dict) -> str:
    """归一化 Stage-B 反例升级层级：显式值优先；缺省时静态波及/变异/孤岛归入 engineering。"""
    raw = str(cx.get("escalation") or "").strip().lower()
    if raw in ("engineering", "agent_repair", "human"):
        return raw
    kind = str(cx.get("kind") or "").strip().upper()
    if kind in ("UNDECLARED_BLAST", "SURVIVING_MUTANT", "ORPHAN_SYMBOL"):
        return "engineering"
    return "human"


def _split_stage_b_ces(stage_b: dict) -> tuple[list[dict], list[dict]]:
    """按 escalation 将软反例单源划分为显式人类拍板项与代理/工程闭环项。"""
    human_ces: list[dict] = []
    engineering_ces: list[dict] = []
    for ce in stage_b.get("counterexamples") or []:
        if not isinstance(ce, dict):
            continue
        esc = _normalize_stage_b_escalation(ce)
        if esc == "human":
            human_ces.append(ce)
        else:
            engineering_ces.append(ce)
    return human_ces, engineering_ces


def _is_stage_b_active(stage_b: dict) -> bool:
    """仅当存在硬阻断或需人类拍板的软反例时才进入 STAGE-B 待裁决态。"""
    if not stage_b.get("present"):
        return False
    human_ces, _ = _split_stage_b_ces(stage_b)
    return bool(human_ces or (stage_b.get("hard_blocks") or []))


def _stage_b_prefill_defaults(ce: dict) -> tuple[str, str, str]:
    """返回软反例一键拍板的自动预填三元组 (reason, law_kind, law_target)。"""
    reason = str(ce.get("default_waive_reason") or "").strip() or _STAGE_B_DEFAULT_WAIVE_REASON
    raw_kind = str(ce.get("default_law_kind") or "").strip()
    law_kind = raw_kind if raw_kind in _STAGE_B_LAW_KINDS else "entry_assertion"
    law_target = (
        str(ce.get("default_law_target") or "").strip()
        or str(ce.get("file") or "").strip()
        or "openspec/topology.json"
    )
    return reason, law_kind, law_target


def _strip_stage_b_coding_noise(text) -> str:
    """剥离 Stage-B 主视口文本中的路径行号、符号调用链、机器枚举码与树标签噪音。"""
    cleaned = _sanitize_display_text(text)
    if not cleaned:
        return ""
    # 先剥离含行号/调用链/kv 的完整复合串，避免 strip_coding_noise 先剥前缀残留 ":42" 之类碎片。
    cleaned = _STAGE_B_KV_PREFIX_RE.sub(" ", cleaned)
    cleaned = _STAGE_B_CALL_CHAIN_RE.sub(" ", cleaned)
    cleaned = _STAGE_B_ARROW_IDENT_RE.sub(" ", cleaned)
    cleaned = _STAGE_B_PATH_LINE_RE.sub(" ", cleaned)
    cleaned = _STAGE_B_EXT_LINE_RE.sub(" ", cleaned)
    cleaned = plan_ir.strip_coding_noise(cleaned)
    cleaned = _STAGE_B_DOTFILE_RE.sub(" ", cleaned)
    cleaned = _STAGE_B_TREE_TOKEN_RE.sub(" ", cleaned)
    cleaned = _STAGE_B_CE_ID_RE.sub(" ", cleaned)
    cleaned = _STAGE_B_ENUM_RE.sub(" ", cleaned)
    cleaned = _STAGE_B_LINE_NO_RE.sub(" ", cleaned)
    cleaned = re.sub(r"(?:->|=>|→|::)", " ", cleaned)
    cleaned = re.sub(r"\(\s*\)|（\s*）|\[\s*\]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"([|;/；，,、])\s*(?:[|;/；，,、]\s*)+", r"\1 ", cleaned)
    cleaned = re.sub(r"^[\s|;/：:，,、-]+|[\s|;/：:，,、-]+$", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _map_file_to_component_label(rel_file: str, plan: dict, brief: dict) -> str:
    """将源码路径映射到简报概念组件纯中文名，兜底为净化后的模块职责或通用中文名。"""
    arch = plan.get("architecture") if isinstance(plan.get("architecture"), dict) else {}
    modules = [m for m in (arch.get("modules") or []) if isinstance(m, dict)]
    mod_by_id = {str(m.get("id")): m for m in modules if m.get("id")}
    ca = brief.get("conceptual_architecture") if isinstance(brief.get("conceptual_architecture"), dict) else {}
    ca_comps = [c for c in (ca.get("components") or []) if isinstance(c, dict)]
    ca_by_id = {str(c.get("id")): c for c in ca_comps if c.get("id")}

    clean_file = str(rel_file or "").strip()
    if ":" in clean_file:
        head, tail = clean_file.rsplit(":", 1)
        if tail.isdigit():
            clean_file = head.strip()
    mod_id = _match_module_by_path(clean_file, modules)
    if not mod_id and clean_file in mod_by_id:
        mod_id = clean_file

    cand_raw = ""
    if mod_id:
        ca_item = ca_by_id.get(mod_id)
        if isinstance(ca_item, dict) and str(ca_item.get("name") or "").strip():
            cand_raw = str(ca_item["name"])
        else:
            mod_item = mod_by_id.get(mod_id)
            if isinstance(mod_item, dict) and str(mod_item.get("role") or "").strip():
                cand_raw = str(mod_item["role"])

    if cand_raw:
        cleaned = _strip_stage_b_coding_noise(cand_raw)
        if cleaned and _CJK_CHAR_RE.search(cleaned):
            return cleaned[:24].rstrip(" 的与和及于至") or "核心业务模块"
    return "核心业务模块"


def _humanize_stage_b_output(raw_val: str, default_text: str, role_prefix: str) -> str:
    txt = str(raw_val or "").strip()
    if not txt:
        return default_text
    if "declared_surface" in txt.lower():
        return default_text
    if _STAGE_B_SCALAR_VAL_RE.match(txt):
        return f"{role_prefix}「{txt}」；{default_text}"
    cleaned = _strip_stage_b_coding_noise(txt)
    if cleaned and _CJK_CHAR_RE.search(cleaned):
        clipped = cleaned[:100].rstrip(" ，,；;、")
        if len(cleaned) > 100:
            clipped += "…"
        return clipped
    return default_text


def _humanize_stage_b_ce(ce: dict, plan: dict, brief: dict) -> dict:
    """将机器反例转译为零路径、零调用栈、零枚举码的纯中文人类决策四要素。"""
    cid = str(ce.get("id") or "")
    rel_file = str(ce.get("file") or ce.get("location") or "")
    comp = _map_file_to_component_label(rel_file, plan, brief)
    if comp == "核心业务模块" and ce.get("module_id"):
        comp = _map_file_to_component_label(str(ce["module_id"]), plan, brief)

    kind_u = str(ce.get("kind") or "").strip().upper()
    if "UNDECLARED_BLAST" in kind_u or "BLAST" in kind_u or "UNDECLARED_EDGE" in kind_u:
        kind_zh = "范围外影响"
        base_title = f"{comp}：改动波及到计划外协作模块"
        default_expected = "本次改动应严格收敛在原定签字边界内，不触及计划外协作模块。"
        default_observed = f"实测「{comp}」产生原定范围外的联动影响，请决定打回收敛、放行或补入长期规则。"
    elif "INVARIANT" in kind_u:
        kind_zh = "基线偏差"
        base_title = f"{comp}：运行表现与原定基线存在差异"
        default_expected = f"「{comp}」在同类输入下应保持与原定基线一致的业务结果与边界行为。"
        default_observed = f"实测发现「{comp}」的运行结果与原定基线出现偏差，请确认是有意调整还是回归缺陷。"
    elif "CORE_SUITE" in kind_u:
        kind_zh = "核心场景回归"
        base_title = f"{comp}：常驻核心端到端守护用例未通过"
        default_expected = "本次改动应保持常驻核心端到端守护用例全部通过，不破坏关键业务主流程。"
        default_observed = f"实测「{comp}」相关常驻核心端到端守护用例未通过，请确认是回归缺陷还是需同步调整基线预期。"
    else:
        kind_zh = "边界待确认"
        base_title = f"{comp}：边界输入处理行为待确认"
        default_expected = f"「{comp}」在异常或边界输入下应按原定契约稳定响应，不出现未预期偏移。"
        default_observed = f"实测发现「{comp}」在边界场景下表现出待核实行为，请结合右侧选项拍板处置。"

    summary_clean = _strip_stage_b_coding_noise(ce.get("title") or "")
    if summary_clean and _CJK_CHAR_RE.search(summary_clean) and len(summary_clean) >= 4:
        summary_short = summary_clean[:32].rstrip(" ，,；;、")
        if summary_short not in base_title:
            topic_title = f"{base_title}（{summary_short}）"
        else:
            topic_title = base_title
    else:
        topic_title = base_title

    expected_text = _humanize_stage_b_output(str(ce.get("baseline_output") or ""), default_expected, "原定返回")
    observed_text = _humanize_stage_b_output(str(ce.get("candidate_output") or ""), default_observed, "当前返回")
    return {
        "id": cid,
        "component_name": comp,
        "kind_zh": kind_zh,
        "topic_title": topic_title,
        "expected_text": expected_text,
        "observed_text": observed_text,
    }


def _load_active_feedback(cdir: Path, plan_sha: str) -> dict | None:
    raw = _load_json_if_exists(cdir / ".osmp" / "feedback.json")
    if not isinstance(raw, dict):
        return None
    items = raw.get("items")
    if not isinstance(items, list) or not items:
        return None
    target_sha = str(raw.get("target_semantic_sha256") or "")
    if target_sha and target_sha != plan_sha:
        return None
    return raw


# ---------------------------------------------------------------------------
# Archify Spec 构造器（Explainer + Architecture + Sequence + Lifecycle + Workflow）
# ---------------------------------------------------------------------------

def _sanitize_arch_spec_details(spec: dict, output_name: str, title_override: str | None = None) -> dict:
    cleaned = json.loads(json.dumps(spec, ensure_ascii=False))
    meta = cleaned.setdefault("meta", {})
    meta["output"] = output_name
    meta["feedback_links"] = False
    if title_override:
        meta["title"] = _clamp_short(title_override, "Architecture")
    elif meta.get("title"):
        meta["title"] = _clamp_short(str(meta["title"]), "Architecture")
    for key in ("components", "connections", "boundaries"):
        for item in cleaned.get(key) or []:
            if isinstance(item, dict):
                if "detail" in item and isinstance(item["detail"], str):
                    item["detail"] = _sanitize_display_text(item["detail"])
                if "label" in item and isinstance(item["label"], str):
                    item["label"] = _clamp_short(item["label"], item.get("id", "node"))
                if "sublabel" in item and isinstance(item["sublabel"], str):
                    item["sublabel"] = _clamp_short(item["sublabel"], "")
    if not cleaned.get("components"):
        cleaned["components"] = [{"id": "workspace", "type": "backend", "label": "workspace"}]
    comp_ids = {c["id"] for c in cleaned["components"]}
    conns = [c for c in (cleaned.get("connections") or []) if c.get("from") in comp_ids and c.get("to") in comp_ids]
    if conns:
        cleaned["connections"] = conns
    else:
        cleaned.pop("connections", None)
    return cleaned


def _infer_participant_type(name: str) -> str:
    low = name.lower()
    if any(k in low for k in ("user", "human", "caller", "client", "reviewer")):
        return "external"
    if any(k in low for k in ("db", "store", "cache", "kv", "ledger", "disk", "state", "port")):
        return "database"
    if any(k in low for k in ("auth", "gate", "guard", "lock", "policy", "verify")):
        return "security"
    if any(k in low for k in ("bus", "queue", "event", "broker", "mq")):
        return "messagebus"
    if any(k in low for k in ("ui", "web", "view", "page", "html")):
        return "frontend"
    return "backend"


def _short_msg_label(text: str, max_len: int = 38) -> str:
    clean = " ".join(_sanitize_display_text(text).split())
    if not clean:
        return "call"
    return plan_ir.clip_display(clean, max_len, ellipsis="...")


def _build_sequence_archify_spec(seq: dict, diag_id: str) -> tuple[dict | None, list[dict]]:
    raw_participants = [str(p).strip() for p in (seq.get("participants") or []) if str(p).strip()]
    fork = seq.get("fork") if isinstance(seq.get("fork"), dict) else {}
    step_groups = (
        ("shared_prefix", seq.get("shared_prefix") or [], "default", None),
        ("branch_before", fork.get("branch_before") or [], "dashed", "removed"),
        ("branch_after", fork.get("branch_after") or [], "emphasis", "added"),
        ("shared_suffix", seq.get("shared_suffix") or [], "default", None),
    )

    for _, items, _, _ in step_groups:
        for item in items:
            if not isinstance(item, dict):
                continue
            for end in (str(item.get("from") or "").strip(), str(item.get("to") or "").strip()):
                if end and end not in raw_participants:
                    raw_participants.append(end)

    if len(raw_participants) == 0:
        return None, []
    if len(raw_participants) == 1:
        raw_participants.insert(0, "Caller")

    p_reg = _IdRegistry()
    p_map: dict[str, str] = {}
    participants: list[dict] = []
    for raw_p in raw_participants:
        pid = p_reg.claim(f"p_{raw_p}")
        p_map[raw_p] = pid
        participants.append({
            "id": pid,
            "type": _infer_participant_type(raw_p),
            "label": _clamp_short(raw_p, pid)[:40],
        })

    m_reg = _IdRegistry()
    messages: list[dict] = []
    step_refs: list[dict] = []
    y_pos = 176
    for grp_name, items, variant, change in step_groups:
        for item in items:
            if not isinstance(item, dict):
                continue
            src_raw = str(item.get("from") or "").strip() or raw_participants[0]
            dst_raw = str(item.get("to") or "").strip() or raw_participants[-1]
            src_id = p_map[src_raw]
            dst_id = p_map[dst_raw]
            action = _sanitize_display_text(item.get("action") or "")
            note = _sanitize_display_text(item.get("note") or "")
            mid = m_reg.claim(f"msg_{grp_name}_{len(messages) + 1}")
            msg: dict = {
                "id": mid,
                "from": src_id,
                "to": dst_id,
                "y": y_pos,
                "label": _short_msg_label(action or grp_name),
                "variant": variant,
            }
            if change:
                msg["change"] = change
            detail_parts = [f"[{grp_name}] {src_raw} -> {dst_raw}"]
            if action:
                detail_parts.append(action)
            if note:
                detail_parts.append(f"note: {note}")
            msg["detail"] = " | ".join(detail_parts)
            messages.append(msg)
            step_refs.append({
                "label": f"{grp_name}: {src_raw} -> {dst_raw}",
                "detail": action or note or grp_name,
                "node": src_id,
                "edge": mid,
            })
            y_pos += 36

    if not messages:
        return None, []

    vw = max(760, min(1100, len(participants) * 165))
    vh = max(480, y_pos + 84)
    spec = {
        "schema_version": 1,
        "diagram_type": "sequence",
        "meta": {
            "title": _clamp_short(str(seq.get("title") or seq.get("id") or "Sequence"), "Sequence"),
            "output": f"{diag_id}.html",
            "viewBox": [vw, vh],
            "column_fit": "spread",
            "feedback_links": False,
        },
        "participants": participants,
        "messages": messages,
    }
    return spec, step_refs


def _infer_lifecycle_state_type(state_name: str, is_first: bool, has_outgoing: bool) -> str:
    low = state_name.lower()
    if is_first:
        return "start"
    if any(k in low for k in ("fail", "err", "reject", "cancel", "expire", "abort", "drift", "stale", "block")):
        return "failure"
    if any(k in low for k in ("wait", "pause", "hold", "pending", "unsigned", "queue")):
        return "waiting"
    if any(k in low for k in ("review", "check", "decide", "audit", "gate", "verify")):
        return "decision"
    if not has_outgoing or any(k in low for k in ("done", "complete", "success", "ready", "signed", "ok", "closed", "resolved", "committed")):
        return "success"
    return "active"


def _find_main_path(start_candidates: list[str], adj: dict[str, list[str]]) -> list[str]:
    best: list[str] = []

    def dfs(node: str, path: list[str], visited: set[str]):
        nonlocal best
        if len(path) > len(best):
            best = list(path)
        for nxt in adj.get(node, ()):
            if nxt in visited:
                continue
            visited.add(nxt)
            path.append(nxt)
            dfs(nxt, path, visited)
            path.pop()
            visited.remove(nxt)

    for start in start_candidates:
        if len(best) >= 5:
            break
        dfs(start, [start], {start})
    return best


def _build_lifecycle_archify_spec(sm: dict, diag_id: str) -> dict | None:
    raw_states = [str(s).strip() for s in (sm.get("states") or []) if str(s).strip()]
    raw_transitions = [t for t in (sm.get("transitions") or []) if isinstance(t, dict)]
    for tr in raw_transitions:
        for key in ("from_state", "to_state"):
            val = str(tr.get(key) or "").strip()
            if val and val not in raw_states:
                raw_states.append(val)
    if len(raw_states) < 2:
        return None

    s_reg = _IdRegistry()
    s_map: dict[str, str] = {}
    for rs in raw_states:
        s_map[rs] = s_reg.claim(f"st_{rs}")

    t_reg = _IdRegistry()
    transitions: list[dict] = []
    adj: dict[str, list[str]] = {s_map[rs]: [] for rs in raw_states}
    has_out: set[str] = set()
    for tr in raw_transitions:
        fr_raw = str(tr.get("from_state") or "").strip()
        to_raw = str(tr.get("to_state") or "").strip()
        if not fr_raw or not to_raw or fr_raw == to_raw:
            continue
        fr_id, to_id = s_map[fr_raw], s_map[to_raw]
        has_out.add(fr_id)
        if to_id not in adj[fr_id]:
            adj[fr_id].append(to_id)
        tid = t_reg.claim(f"tr_{tr.get('id') or f'{fr_raw}_{to_raw}'}")
        op = str(tr.get("op") or "keep")
        variant = "dashed" if op == "remove" else ("emphasis" if op == "add" else "default")
        change = {"add": "added", "modify": "modified", "remove": "removed"}.get(op, "unchanged")
        fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
        detail_lines = [
            f"event: {_sanitize_display_text(tr.get('event') or '')}",
            f"guard: {_sanitize_display_text(tr.get('guard') or '')}",
            f"action: {_sanitize_display_text(tr.get('action') or '')}",
            f"DISK: {_sanitize_display_text(fp.get('disk') or '')}",
            f"MEM: {_sanitize_display_text(fp.get('memory') or '')}",
            f"RETRY: {_sanitize_display_text(fp.get('retry') or '')}",
        ]
        transitions.append({
            "id": tid,
            "from": fr_id,
            "to": to_id,
            "label": _short_msg_label(str(tr.get("event") or tr.get("id") or "next"), 28),
            "variant": variant,
            "change": change,
            "detail": "\n".join(detail_lines),
        })

    if not transitions:
        return None

    ordered_ids = [s_map[rs] for rs in raw_states]
    main_path = _find_main_path(ordered_ids, adj)
    if len(main_path) < 2:
        return None

    states: list[dict] = []
    for idx, rs in enumerate(raw_states):
        sid = s_map[rs]
        states.append({
            "id": sid,
            "type": _infer_lifecycle_state_type(rs, idx == 0, sid in has_out),
            "label": _clamp_short(rs, sid)[:40],
        })

    return {
        "schema_version": 3,
        "diagram_type": "lifecycle",
        "meta": {
            "title": _clamp_short(str(sm.get("title") or sm.get("id") or "State Machine"), "State Machine"),
            "output": f"{diag_id}.html",
            "feedback_links": False,
        },
        "mainPath": main_path,
        "states": states,
        "transitions": transitions,
    }


def _short_wo_label(wo_id: str) -> str:
    if len(wo_id) <= 22:
        return wo_id
    return wo_id[:19] + "..."


def _build_workflow_archify_spec(orders: list, diag_id: str) -> dict | None:
    if not orders:
        return None
    by_wave: dict[int, list[dict]] = {}
    for wo in orders:
        by_wave.setdefault(int(wo.get("wave") or 1), []).append(wo)

    l_reg = _IdRegistry()
    n_reg = _IdRegistry()
    lanes: list[dict] = []
    nodes: list[dict] = []
    wo_node_map: dict[str, str] = {}
    wave_lane_map: dict[int, str] = {}

    for w in sorted(by_wave):
        lid = l_reg.claim(f"lane_wave_{w}")
        wave_lane_map[w] = lid
        lanes.append({"id": lid, "label": f"Wave {w}"})
        for idx, wo in enumerate(by_wave[w]):
            wo_id = str(wo.get("wo_id") or f"WO-{w}-{idx + 1}")
            nid = n_reg.claim(f"wo_{wo_id}")
            wo_node_map[wo_id] = nid
            st = str(wo.get("status") or "pending")
            ntype = "security" if st == "partial" else ("database" if st == "done" else "backend")
            col = idx % 4
            leaves = ", ".join(str(x) for x in (wo.get("leaves") or []))
            touches = ", ".join(str(x) for x in (wo.get("touches") or []))
            nodes.append({
                "id": nid,
                "lane": lid,
                "col": col,
                "type": ntype,
                "label": _short_wo_label(wo_id),
                "sublabel": f"{st} · w={wo.get('weight', 1)}",
                "width": 148,
                "detail": f"{wo_id}\nwave: {w} | status: {st} | weight: {wo.get('weight', 1)} | reason: {wo.get('batch_reason', '')}\nleaves: {leaves}\ntouches: {touches}",
            })

    e_reg = _IdRegistry()
    edges: list[dict] = []
    for wo in orders:
        dst_wo = str(wo.get("wo_id") or "")
        dst_id = wo_node_map.get(dst_wo)
        if not dst_id:
            continue
        for dep_wo in wo.get("depends_on_wos") or []:
            src_id = wo_node_map.get(str(dep_wo))
            if src_id and src_id != dst_id:
                edges.append({
                    "id": e_reg.claim(f"dep_{dep_wo}_{dst_wo}"),
                    "from": src_id,
                    "to": dst_id,
                    "variant": "default",
                })

    return {
        "schema_version": 2,
        "diagram_type": "workflow",
        "meta": {
            "title": "Wave Work Orders DAG",
            "output": f"{diag_id}.html",
            "feedback_links": False,
        },
        "lanes": lanes,
        "nodes": nodes,
        "edges": edges,
    }


def _chunk_text(text: str, limit: int = _SNIPPET_CHUNK_LIMIT) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    buf: list[str] = []
    buf_len = 0
    for line in text.splitlines(keepends=True):
        if len(line) > limit:
            if buf:
                chunks.append("".join(buf))
                buf, buf_len = [], 0
            for start in range(0, len(line), limit):
                chunks.append(line[start : start + limit])
            continue
        if buf_len + len(line) > limit and buf:
            chunks.append("".join(buf))
            buf, buf_len = [], 0
        buf.append(line)
        buf_len += len(line)
    if buf:
        chunks.append("".join(buf))
    return chunks or [""]


def _extract_raw_symptom(plan: dict) -> str:
    symptom = plan.get("symptom") if isinstance(plan.get("symptom"), dict) else {}
    return str(symptom.get("user_quote") or symptom.get("title") or plan.get("why") or plan.get("change") or "").strip()


def _condense_headline(text: str, limit: int = 84) -> tuple[str, bool]:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(clean) <= limit:
        return clean, False
    for sep in ("。", "！", "？", "；", ". ", "; "):
        idx = clean.find(sep)
        if 18 <= idx <= limit:
            return clean[: idx + len(sep.strip())].strip(), True
    for sep in ("，", ", "):
        idx = clean.find(sep)
        if 24 <= idx <= limit:
            return clean[:idx].strip(), True
    return clean[:limit].rstrip("，,；;：: "), True


def _clean_brief_plain(text, limit: int | None = None, fallback: str = "") -> str:
    cleaned = plan_ir.strip_coding_noise(_sanitize_display_text(text))
    cleaned = _strip_main_viewport_noise(cleaned, strip_transitions=True)
    if not cleaned:
        return fallback
    if limit is not None:
        return plan_ir.clip_display(cleaned, limit)
    return cleaned


def _build_compact_arch_spec(
    norm: dict,
    brief: dict,
    diag_id: str,
    implicit_edges: list,
) -> tuple[dict, list[dict]]:
    """构造第二幕紧凑概念架构图（节点 <= 5）及与之 target 对应的导览步骤。"""
    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    all_mods = [m for m in (arch.get("modules") or []) if isinstance(m, dict) and str(m.get("id") or "").strip()]
    mod_by_id = {str(m["id"]): m for m in all_mods}
    edges = [e for e in (arch.get("edges") or []) if isinstance(e, dict)]

    ca = brief.get("conceptual_architecture") if isinstance(brief.get("conceptual_architecture"), dict) else {}
    ca_comps = [c for c in (ca.get("components") or []) if isinstance(c, dict) and str(c.get("id") or "").strip()]
    ca_by_id = {str(c["id"]): c for c in ca_comps}
    pruned_keep_count = int(ca.get("pruned_keep_count") or 0)

    selected_ids: list[str] = []
    for raw_sid in ca.get("selected_module_ids") or []:
        sid_str = str(raw_sid or "").strip()
        if sid_str and sid_str in mod_by_id and sid_str not in selected_ids:
            selected_ids.append(sid_str)
        if len(selected_ids) >= 5:
            break
    if not selected_ids:
        for c in ca_comps:
            cid = str(c["id"])
            if cid not in selected_ids:
                selected_ids.append(cid)
            if len(selected_ids) >= 5:
                break
    if not selected_ids:
        for m in all_mods:
            if m.get("op", "keep") != "keep":
                mid = str(m["id"])
                if mid not in selected_ids:
                    selected_ids.append(mid)
                if len(selected_ids) >= 5:
                    break
    if not selected_ids:
        for m in all_mods[:3]:
            selected_ids.append(str(m["id"]))

    if len(selected_ids) < 5 and not ca.get("selected_module_ids"):
        selected_set = set(selected_ids)
        neighbor_added = 0
        for edge in edges:
            if edge.get("op", "keep") == "keep":
                continue
            fr = str(edge.get("from") or "").strip()
            to = str(edge.get("to") or "").strip()
            if fr in selected_set or to in selected_set:
                for cand in (fr, to):
                    if cand and cand in mod_by_id and cand not in selected_set:
                        selected_ids.append(cand)
                        selected_set.add(cand)
                        neighbor_added += 1
                        if neighbor_added >= 2 or len(selected_ids) >= 5:
                            break
            if neighbor_added >= 2 or len(selected_ids) >= 5:
                break

    if not selected_ids:
        selected_ids = ["core"]
    if pruned_keep_count == 0 and all_mods:
        sel_set = set(selected_ids)
        pruned_keep_count = sum(1 for m in all_mods if str(m["id"]) not in sel_set and m.get("op", "keep") == "keep")

    c_reg = _IdRegistry()
    raw_to_safe: dict[str, str] = {}
    components: list[dict] = []
    for raw_id in selected_ids:
        sid = c_reg.claim(f"arch_{raw_id}")
        raw_to_safe[raw_id] = sid
        ca_item = ca_by_id.get(raw_id) or {}
        mod_item = mod_by_id.get(raw_id) or {}
        op_val = str(ca_item.get("change") or mod_item.get("op") or "keep")
        if op_val not in _OP_ZH_LABELS:
            op_val = "keep"
        label_src = ca_item.get("name") or mod_item.get("role") or raw_id
        authored = str(mod_item.get("label") or "").strip()
        label = authored or plan_ir._compact_node_phrase(label_src, max_chars=8, is_question=False) or "核心模块"
        detail_src = ca_item.get("responsibility") or mod_item.get("role") or label
        detail = _clean_brief_plain(detail_src, limit=80, fallback=label)
        components.append({
            "id": sid,
            "type": _infer_participant_type(f"{raw_id} {label}"),
            "label": label,
            "sublabel": _OP_ZH_LABELS[op_val],
            "detail": detail,
        })

    connections: list[dict] = []
    seen_pairs: set[tuple[str, str]] = set()
    ordered_edges = sorted(edges, key=lambda e: 0 if e.get("op", "keep") != "keep" else 1)
    for edge in ordered_edges:
        fr_raw = str(edge.get("from") or "").strip()
        to_raw = str(edge.get("to") or "").strip()
        fr_s = raw_to_safe.get(fr_raw)
        to_s = raw_to_safe.get(to_raw)
        if not fr_s or not to_s or fr_s == to_s or (fr_s, to_s) in seen_pairs:
            continue
        seen_pairs.add((fr_s, to_s))
        e_op = str(edge.get("op") or "keep")
        conn: dict = {"from": fr_s, "to": to_s}
        e_raw = _sanitize_display_text(edge.get("reason") or edge.get("contract") or "")
        e_label = plan_ir._compact_node_phrase(e_raw, max_chars=7, is_question=False) if e_raw.strip() else ""
        if e_label:
            conn["label"] = e_label
        if e_op == "remove":
            conn["variant"] = "dashed"
        connections.append(conn)
        if len(connections) >= 8:
            break

    spec: dict = {
        "schema_version": 1,
        "diagram_type": "architecture",
        "meta": {
            "title": "高层架构全景",
            "output": f"{diag_id}.html",
            "feedback_links": False,
        },
        "layout": {"mode": "auto"},
        "components": components,
    }
    if connections:
        spec["connections"] = connections

    first_node = components[0]["id"]
    wt_limit = 4 if implicit_edges else 5
    step_items: list[dict] = []
    for idx, w in enumerate((ca.get("walkthrough") or [])[:wt_limit]):
        if not isinstance(w, dict):
            continue
        title = _clean_brief_plain(w.get("title"), limit=36, fallback="核心职责演进")
        expl = _clean_brief_plain(w.get("explanation"), limit=90, fallback=title)
        focus = raw_to_safe.get(str(w.get("focus_id") or "").strip()) or first_node
        step_items.append({
            "text": _escape_inline_md(title),
            "detail": _escape_inline_md(expl),
            "target": {"diagram": diag_id, "node": focus},
        })

    if implicit_edges and len(step_items) < 5:
        step_items.append({
            "text": "检出跨模块隐式耦合",
            "detail": _escape_inline_md(
                f"探测到 {len(implicit_edges)} 条未声明的跨模块共享状态通道，完整信道名与读写符号已收底至页尾契约附录。"
            ),
            "target": {"diagram": diag_id, "node": first_node},
        })

    comp_idx = 0
    while len(step_items) < 2:
        comp = components[min(comp_idx, len(components) - 1)]
        step_items.append({
            "text": _escape_inline_md(f"{comp['sublabel']} {comp['label']}"),
            "detail": _escape_inline_md(comp.get("detail") or comp["label"]),
            "target": {"diagram": diag_id, "node": comp["id"]},
        })
        comp_idx += 1

    if pruned_keep_count > 0 and step_items:
        all_details = " ".join(s.get("detail", "") for s in step_items)
        if "保持不变" not in all_details:
            step_items[-1]["detail"] = _escape_inline_md(
                f"{step_items[-1]['detail']} 其余 {pruned_keep_count} 个底座模块保持不变。"
            )

    return spec, step_items


def _short_clause(text, limit: int, fallback: str) -> str:
    cleaned = plan_ir.strip_coding_noise(_sanitize_display_text(text))
    cleaned = " ".join(cleaned.split()).strip(" 。；;，,、：:")
    if not cleaned:
        return fallback
    return plan_ir.fit_display_width(cleaned, limit).rstrip("的与和及于至") or fallback


def _fit_archify_px(text, max_px: float, fallback: str) -> str:
    """按 Archify 中英文像素估算值安全裁剪节点短标，避免超出 node.width 报渲染错误。"""
    cleaned = plan_ir.strip_coding_noise(_sanitize_display_text(text))
    cleaned = " ".join(cleaned.split()).strip(" 。；;，,、：:")
    if not cleaned:
        cleaned = fallback
    fitted = plan_ir.fit_display_width(cleaned, max_px / 13.8, ascii_w=7.6 / 13.8)
    return fitted.rstrip("的与和及于至") or fallback


def _build_algorithm_diagram_spec(
    alg: dict,
    diag_id: str,
    title: str,
    preserve_explicit_text: bool,
) -> tuple[str, dict, list[dict]]:
    """编译第三幕同源机理真图：sequence -> decision_flow 分叉图；state_machine -> lifecycle 状态图。"""
    gm = alg.get("graph_model") if isinstance(alg.get("graph_model"), dict) else None
    raw_steps = [s for s in (alg.get("steps") or []) if isinstance(s, dict)]
    if not raw_steps:
        pre = str(alg.get("preconditions") or "").strip() or "接收输入并检查前置边界条件"
        mechs = [str(m).strip() for m in (alg.get("core_mechanics") or []) if str(m).strip()]
        inv = str(alg.get("invariants") or "").strip() or "保持核心契约闭合且零状态丢失"
        raw_steps = plan_ir._build_algorithm_steps(pre, mechs or ["执行核心状态委托与校验机制"], inv)
    capped_steps = raw_steps if len(raw_steps) <= 5 else (raw_steps[:4] + [raw_steps[-1]])

    def _fmt_step_text(val: str, limit: int, fallback: str) -> str:
        if preserve_explicit_text:
            cleaned = _strip_main_viewport_noise(_sanitize_display_text(val), strip_transitions=False)
            return cleaned or fallback
        return _clean_brief_plain(val, limit=limit, fallback=fallback)

    # 情形 B：state_lifecycle -> Archify v3 lifecycle 状态转移图（<=5 态，mainPath 2..3 态）
    if gm and gm.get("kind") == "state_lifecycle":
        states_in = [s for s in (gm.get("states") or []) if isinstance(s, dict) and s.get("id")]
        trs_in = [t for t in (gm.get("transitions") or []) if isinstance(t, dict) and t.get("from") and t.get("to")]
        main_path = [str(x) for x in (gm.get("main_path") or []) if str(x)]
        valid_sids = {str(s["id"]) for s in states_in}
        main_path = [sid for sid in main_path if sid in valid_sids][:3]
        if 2 <= len(states_in) <= 5 and trs_in and len(main_path) >= 2:
            raw_to_clean_sid: dict[str, str] = {}
            lc_states: list[dict] = []
            for s_idx, s in enumerate(states_in):
                raw_sid = str(s["id"])
                clean_sid = f"state_{s_idx + 1}"
                raw_to_clean_sid[raw_sid] = clean_sid
                lc_states.append({
                    "id": clean_sid,
                    "type": str(s.get("type") or "active"),
                    "label": _short_clause(s.get("label") or f"状态{s_idx + 1}", 9, "受控状态"),
                })
            clean_main_path = [raw_to_clean_sid[sid] for sid in main_path if sid in raw_to_clean_sid]
            lc_transitions: list[dict] = []
            for t_idx, t in enumerate(trs_in):
                fr_raw = str(t["from"])
                to_raw = str(t["to"])
                if fr_raw not in valid_sids or to_raw not in valid_sids or fr_raw == to_raw:
                    continue
                lc_transitions.append({
                    "id": f"tr_{t_idx + 1}",
                    "from": raw_to_clean_sid[fr_raw],
                    "to": raw_to_clean_sid[to_raw],
                    "label": _short_clause(t.get("label") or "状态迁移", 8, "状态迁移"),
                    "variant": str(t.get("variant") or "default"),
                    "change": str(t.get("change") or "unchanged"),
                    "detail": _clean_brief_plain(t.get("detail") or "", limit=90, fallback="状态迁移"),
                })
            if lc_transitions and len(clean_main_path) >= 2:
                lc_spec = {
                    "schema_version": 3,
                    "diagram_type": "lifecycle",
                    "meta": {
                        "title": _clean_brief_plain(title, limit=24, fallback="状态生命周期"),
                        "output": f"{diag_id}.html",
                        "feedback_links": False,
                    },
                    "mainPath": clean_main_path,
                    "states": lc_states,
                    "transitions": lc_transitions,
                }
                gm_targets = [t for t in (gm.get("step_targets") or []) if isinstance(t, dict)]
                step_items: list[dict] = []
                for idx, rs in enumerate(capped_steps):
                    disp_lbl = _fmt_step_text(str(rs.get("label") or ""), 18, "状态判据校验")
                    disp_dtl = _fmt_step_text(str(rs.get("detail") or disp_lbl), 90, disp_lbl)
                    tgt_node = ""
                    if idx < len(gm_targets):
                        cand = str(gm_targets[idx].get("node_id") or "")
                        if cand in raw_to_clean_sid:
                            tgt_node = raw_to_clean_sid[cand]
                    if not tgt_node:
                        tgt_node = lc_states[min(idx, len(lc_states) - 1)]["id"]
                    step_items.append({
                        "text": _escape_inline_md(disp_lbl),
                        "detail": _escape_inline_md(disp_dtl),
                        "target": {"diagram": diag_id, "node": tgt_node},
                    })
                return "lifecycle", lc_spec, step_items

    # 情形 A（及安全回退）：decision_flow -> 双/三泳道 4 列判定分叉 workflow 图
    if not gm or gm.get("kind") != "decision_flow":
        gm = plan_ir._build_decision_flow_graph_model(alg, None, "core_logic")

    entry_in = gm.get("entry") or {}
    gate_in = gm.get("decision_gate") or {}
    actions_in = [a for a in (gm.get("new_actions") or []) if isinstance(a, dict)]
    goal_in = gm.get("invariant_goal") or {}
    legacy_in = gm.get("blocked_legacy") or {}

    if not actions_in:
        actions_in = [{"id": "new_act_1", "label": "执行新主路径", "detail": title, "change": "added"}]

    n_reg = _IdRegistry()
    e_reg = _IdRegistry()
    entry_id = n_reg.claim(str(entry_in.get("id") or "entry"))
    gate_id = n_reg.claim(str(gate_in.get("id") or "decision_gate"))
    act_ids = [n_reg.claim(str(a.get("id") or f"new_act_{i + 1}")) for i, a in enumerate(actions_in[:2])]
    goal_id = n_reg.claim(str(goal_in.get("id") or "invariant_goal"))
    legacy_id = n_reg.claim(str(legacy_in.get("id") or "blocked_legacy"))

    lane_new_id = "lane_new"
    lane_old_id = "lane_old"
    if len(act_ids) == 2:
        lane_step_id = "lane_coop"
        lanes = [
            {"id": lane_new_id, "label": "新机制主路径"},
            {"id": lane_step_id, "label": "协同校验动作"},
            {"id": lane_old_id, "label": "旧路径阻断"},
        ]
    else:
        lane_step_id = lane_new_id
        lanes = [
            {"id": lane_new_id, "label": "新机制主路径"},
            {"id": lane_old_id, "label": "旧路径阻断"},
        ]

    node_width = 124
    lbl_px = float(node_width - 12)
    gate_raw = plan_ir._compact_node_phrase(
        str(gate_in.get("label") or "分叉判定"),
        max_chars=8,
        is_question=True,
    ).rstrip("？?")
    gate_core = _fit_archify_px(
        gate_raw or "分叉判定",
        float(node_width - 22),
        "分叉判定",
    ).rstrip("？?")
    gate_label = (gate_core or "分叉判定") + "?"

    nodes: list[dict] = [
        {
            "id": entry_id,
            "lane": lane_new_id,
            "col": 0,
            "type": "external",
            "label": _fit_archify_px(
                plan_ir._compact_node_phrase(entry_in.get("label") or "接收变更输入", max_chars=8),
                lbl_px,
                "接收输入",
            ),
            "width": node_width,
            "detail": _clean_brief_plain(entry_in.get("detail") or "", limit=90, fallback="入口前提"),
        },
        {
            "id": gate_id,
            "lane": lane_new_id,
            "col": 1,
            "type": "security",
            "label": gate_label,
            "width": node_width,
            "detail": _clean_brief_plain(gate_in.get("detail") or "", limit=90, fallback="核心判定分叉"),
        },
        {
            "id": act_ids[0],
            "lane": lane_new_id,
            "col": 2,
            "type": "backend",
            "label": _fit_archify_px(
                plan_ir._compact_node_phrase(actions_in[0].get("label") or "执行新路径", max_chars=8),
                lbl_px,
                "新主路径",
            ),
            "width": node_width,
            "change": "added",
            "detail": _clean_brief_plain(actions_in[0].get("detail") or "", limit=90, fallback="新机制主动作"),
        },
    ]
    if len(act_ids) == 2:
        nodes.append({
            "id": act_ids[1],
            "lane": lane_step_id,
            "col": 2,
            "type": "backend",
            "label": _fit_archify_px(
                plan_ir._compact_node_phrase(actions_in[1].get("label") or "协同校验", max_chars=8),
                lbl_px,
                "协同校验",
            ),
            "width": node_width,
            "change": "added",
            "detail": _clean_brief_plain(actions_in[1].get("detail") or "", limit=90, fallback="协同校验动作"),
        })
    nodes.append({
        "id": goal_id,
        "lane": lane_new_id,
        "col": 3,
        "type": "security",
        "label": _fit_archify_px(
            plan_ir._compact_node_phrase(goal_in.get("label") or "契约守恒收口", max_chars=8),
            lbl_px,
            "守恒收口",
        ),
        "width": node_width,
        "change": "modified",
        "detail": _clean_brief_plain(goal_in.get("detail") or "", limit=90, fallback="守恒终态"),
    })
    nodes.append({
        "id": legacy_id,
        "lane": lane_old_id,
        "col": 2,
        "type": "backend",
        "label": _fit_archify_px(
            plan_ir._compact_node_phrase(legacy_in.get("label") or "阻断旧路径", max_chars=8),
            lbl_px,
            "旧路径",
        ),
        "sublabel": _fit_archify_px(
            plan_ir._compact_node_phrase(legacy_in.get("sublabel") or "失步风险", max_chars=7),
            float(node_width - 18),
            "失步风险",
        ),
        "width": node_width,
        "change": "removed",
        "detail": _clean_brief_plain(legacy_in.get("detail") or "", limit=90, fallback="淘汰旧路径"),
    })

    edges: list[dict] = [
        {"id": e_reg.claim("edge_entry_gate"), "from": entry_id, "to": gate_id, "variant": "default"},
        {"id": e_reg.claim("edge_gate_new"), "from": gate_id, "to": act_ids[0], "label": "新路径", "variant": "emphasis"},
    ]
    if len(act_ids) == 2:
        edges.append({"id": e_reg.claim("edge_act_chain"), "from": act_ids[0], "to": act_ids[1], "variant": "emphasis"})
        edges.append({"id": e_reg.claim("edge_act_goal"), "from": act_ids[1], "to": goal_id, "variant": "emphasis"})
    else:
        edges.append({"id": e_reg.claim("edge_act_goal"), "from": act_ids[0], "to": goal_id, "variant": "emphasis"})
    edges.append({"id": e_reg.claim("edge_gate_old"), "from": gate_id, "to": legacy_id, "label": "旧路径", "variant": "dashed"})

    id_lookup = {
        "entry": entry_id,
        "decision_gate": gate_id,
        "new_act_1": act_ids[0],
        "invariant_goal": goal_id,
        "blocked_legacy": legacy_id,
    }
    if len(act_ids) == 2:
        id_lookup["new_act_2"] = act_ids[1]

    step_items = []
    gm_targets = [t for t in (gm.get("step_targets") or []) if isinstance(t, dict)]
    total = len(capped_steps)
    for idx, rs in enumerate(capped_steps):
        disp_lbl = _fmt_step_text(str(rs.get("label") or ""), 18, "核心判据校验")
        disp_dtl = _fmt_step_text(str(rs.get("detail") or disp_lbl), 90, disp_lbl)
        tgt = ""
        if idx < len(gm_targets):
            tgt = id_lookup.get(str(gm_targets[idx].get("node_id") or ""), "")
        if not tgt:
            if idx == 0:
                tgt = entry_id
            elif idx == total - 1:
                tgt = goal_id
            elif idx == 1:
                tgt = act_ids[0]
            elif idx == 2 and len(act_ids) == 2:
                tgt = act_ids[1]
            else:
                tgt = gate_id
        step_items.append({
            "text": _escape_inline_md(disp_lbl),
            "detail": _escape_inline_md(disp_dtl),
            "target": {"diagram": diag_id, "node": tgt},
        })

    spec = {
        "schema_version": 2,
        "diagram_type": "workflow",
        "meta": {
            "title": _clean_brief_plain(title, limit=24, fallback="核心判定分叉"),
            "output": f"{diag_id}.html",
            "feedback_links": False,
            "legend": {"mode": "hidden"},
        },
        "lanes": lanes,
        "nodes": nodes,
        "edges": edges,
    }
    return "workflow", spec, step_items


def _synthesize_tech_overview_line(norm: dict, brief: dict, goal_sentence: str) -> str:
    ca = brief.get("conceptual_architecture") if isinstance(brief.get("conceptual_architecture"), dict) else {}
    raw_ov = _strip_banned_answer_words(_sanitize_display_text(ca.get("overview") or ""))
    cand_ov = plan_ir._extract_clean_complete_sentence(raw_ov, max_len=68)
    if cand_ov and cand_ov.rstrip("。") != goal_sentence.rstrip("。"):
        return cand_ov

    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    all_mods = [m for m in (arch.get("modules") or []) if isinstance(m, dict)]
    changed_mods = sum(1 for m in all_mods if m.get("op", "keep") != "keep")
    algs = [a for a in (brief.get("core_algorithms") or []) if isinstance(a, dict)]
    alg_names = [
        plan_ir._compact_node_phrase(str(a.get("title") or ""), max_chars=12, is_question=False)
        for a in algs
        if str(a.get("title") or "").strip()
    ]
    if changed_mods > 0 and alg_names:
        return plan_ir._ensure_complete_period(
            f"调整 {changed_mods} 个核心模块，落地{'与'.join(alg_names[:2])}等 {len(alg_names)} 项核心机制"
        )
    if changed_mods > 0:
        return plan_ir._ensure_complete_period(
            f"围绕 {changed_mods} 个变更模块收口职责与契约边界，其余底座模块保持不变"
        )
    if alg_names:
        return plan_ir._ensure_complete_period(
            f"聚焦{'与'.join(alg_names[:2])}等 {len(alg_names)} 项核心机制演进"
        )
    return "通过分层投影收敛核心模块与关键算法审阅面，保持底层契约完整。"


def _build_answer_section(plan: dict, proj: dict, lock_info: dict, orders: list, stage_b: dict, truth_envelope: dict) -> dict:
    brief = proj.get("executive_brief")
    if not isinstance(brief, dict):
        brief = plan_ir.build_executive_brief_projection(plan)
    bg = brief.get("background_and_goals") if isinstance(brief.get("background_and_goals"), dict) else {}
    is_explicit = brief.get("source_mode") == "explicit"

    goal_raw = _strip_main_viewport_noise(_strip_banned_answer_words(_sanitize_display_text(bg.get("goal") or "")))
    if is_explicit and 0 < len(goal_raw) <= 56 and "…" not in goal_raw:
        goal = plan_ir._ensure_complete_period(goal_raw)
    else:
        goal = plan_ir._extract_clean_complete_sentence(goal_raw, max_len=56)
    goal = goal or "收敛高层设计与核心算法审阅视图。"

    pain_raw = _strip_main_viewport_noise(_strip_banned_answer_words(_sanitize_display_text(bg.get("pain_point") or "")))
    pain = plan_ir._extract_clean_complete_sentence(pain_raw, max_len=68) or "审阅焦点与底层账目混排，难以快速抓住高层设计。"
    if pain.rstrip("。") == goal.rstrip("。"):
        pain = "审阅页信息过载且底层细节铺开，难以快速把握变更核心。"

    tech_summary = _strip_main_viewport_noise(_synthesize_tech_overview_line(plan, brief, goal))

    scope_raw = _strip_main_viewport_noise(_strip_banned_answer_words(_sanitize_display_text(bg.get("scope_boundary") or "")))
    scope_b = (
        plan_ir._extract_clean_complete_sentence(scope_raw, max_len=72, strip_leading_no=True)
        or "限定在已声明模块与契约边界内执行。"
    )

    reasons = [
        f"当前痛点：{pain}",
        f"技术概要：{tech_summary}",
        f"范围与边界：{scope_b}",
    ]

    posture_raw = str(brief.get("core_suite_posture") or "").strip()
    eff_cs_proj = proj.get("core_suite") if isinstance(proj.get("core_suite"), dict) else None
    if eff_cs_proj is not None and (not posture_raw or "0 项" in posture_raw):
        raw_cs_op = str(eff_cs_proj.get("op") or "").strip()
        if raw_cs_op == "remove":
            posture_raw = "常驻核心端到端守护：本次计划申请移除既有核心套件契约"
        else:
            cs_paths = [p for p in (eff_cs_proj.get("case_paths") or []) if str(p).strip()]
            ci_files = [m for m in (eff_cs_proj.get("ci_manifests") or []) if str(m).strip()]
            if cs_paths or ci_files:
                posture_raw = (
                    f"常驻核心端到端守护：已绑定持续集成核心套件"
                    f"（受控核心路径 {len(cs_paths)} 项，持续集成清单 {len(ci_files)} 份"
                )
                cs_rate = eff_cs_proj.get("min_mutation_kill_rate")
                if isinstance(cs_rate, (int, float)) and not isinstance(cs_rate, bool):
                    posture_raw += f"，最低变异击杀门限 {int(round(cs_rate * 100))}%"
                posture_raw += "）"
            else:
                posture_raw = "常驻核心端到端守护：继承既有持续集成核心套件契约"
    if posture_raw:
        posture_clean = _strip_main_viewport_noise(_strip_banned_answer_words(_sanitize_display_text(posture_raw)))
        if posture_clean:
            reasons.append(plan_ir._ensure_complete_period(posture_clean))

    status_key = "STAGE-B" if _is_stage_b_active(stage_b) else str(lock_info.get("status") or "UNSIGNED")
    status_zh = {
        "UNSIGNED": "待签字",
        "SIGNED": "已签字锁定",
        "DRIFTED": "锁已漂移",
        "STAGE-B": "反例待裁决",
    }.get(status_key, status_key)
    unit_count = len(plan_ir.derive_review_units(plan))
    scope_txt = _strip_banned_answer_words(f"高层审阅焦点：{unit_count} 项 | 状态：{status_zh}")
    return {
        "summary": _escape_inline_md(goal),
        "span": 12,
        "reasons": [_escape_inline_md(r) for r in reasons],
        "scope": _escape_inline_md(scope_txt),
    }


def _build_stage_b_impact_guide_panel(
    id_reg: _IdRegistry,
    human_entries: list[dict],
) -> dict:
    """构造 Stage-B 原生 Archify .guided 左右并排影响定位图面板（纯中文零路径）。"""
    pid = id_reg.claim("stage_b_impact_guide", preferred=_STAGE_B_GUIDE_PANEL_ID)
    diag_id = id_reg.claim("diag_stage_b_impact")

    grouped: list[dict] = []
    group_map: dict[str, dict] = {}
    for entry in human_entries:
        cname = str(entry.get("component_name") or "核心业务模块")
        grp = group_map.get(cname)
        if grp is None:
            grp = {"name": cname, "items": []}
            group_map[cname] = grp
            grouped.append(grp)
        grp["items"].append(entry)

    if len(grouped) > 3:
        head = grouped[:2]
        tail_items: list[dict] = []
        for g in grouped[2:]:
            tail_items.extend(g["items"])
        head.append({"name": f"其余{len(grouped) - 2}个模块", "items": tail_items})
        grouped = head

    n_reg = _IdRegistry()
    e_reg = _IdRegistry()
    node_width = 128
    lbl_px = float(node_width - 12)
    sub_px = float(node_width - 18)

    lanes: list[dict] = []
    boundary_id = n_reg.claim("sb_boundary")
    decision_id = n_reg.claim("sb_decision")
    nodes: list[dict] = []
    edges: list[dict] = []
    comp_node_ids: list[str] = []

    for idx, grp in enumerate(grouped):
        lane_id = f"lane_impact_{idx + 1}"
        lane_lbl = "主影响路径" if idx == 0 else f"关联影响{idx + 1}"
        lanes.append({"id": lane_id, "label": lane_lbl})

        if idx == 0:
            nodes.append({
                "id": boundary_id,
                "lane": lane_id,
                "col": 0,
                "type": "security",
                "label": _fit_archify_px("原定签字边界", lbl_px, "原定边界"),
                "sublabel": _fit_archify_px("已确认基线", sub_px, "设计基线"),
                "width": node_width,
                "detail": "以已签字确认的高层设计与边界契约作为对比基线。",
            })

        comp_nid = n_reg.claim(f"sb_comp_{idx + 1}")
        comp_node_ids.append(comp_nid)
        kinds_seen = []
        for it in grp["items"]:
            kz = str(it.get("kind_zh") or "待确认")
            if kz not in kinds_seen:
                kinds_seen.append(kz)
        sub_txt = f"{kinds_seen[0]}·{len(grp['items'])}项"
        nodes.append({
            "id": comp_nid,
            "lane": lane_id,
            "col": 1,
            "type": "backend",
            "label": _fit_archify_px(grp["name"], lbl_px, "核心模块"),
            "sublabel": _fit_archify_px(sub_txt, sub_px, "待确认"),
            "width": node_width,
            "change": "modified",
            "detail": _clamp_short(grp["items"][0].get("topic_title") or grp["name"], grp["name"]),
        })

        if idx == 0:
            nodes.append({
                "id": decision_id,
                "lane": lane_id,
                "col": 2,
                "type": "security",
                "label": _fit_archify_px("待拍板处置", lbl_px, "待拍板"),
                "sublabel": _fit_archify_px(f"共{len(human_entries)}项待定", sub_px, "待定"),
                "width": node_width,
                "detail": "在下方清单中逐项选择打回修改、直接放行或固化为长期规则。",
            })

        edges.append({
            "id": e_reg.claim(f"edge_b_to_c{idx + 1}"),
            "from": boundary_id,
            "to": comp_nid,
            "variant": "default",
        })
        edges.append({
            "id": e_reg.claim(f"edge_c{idx + 1}_to_d"),
            "from": comp_nid,
            "to": decision_id,
            "variant": "emphasis",
        })

    step_items: list[dict] = [
        {
            "id": id_reg.claim("sb_guide_step_1"),
            "text": "核对原定签字边界",
            "detail": "以签字锁定时的设计预期为基线，区分工程自闭环项与真正需要您拍板的偏差。",
            "target": {"diagram": diag_id, "node": boundary_id},
        }
    ]
    for g_idx, grp in enumerate(grouped[:2]):
        first_topic = str(grp["items"][0].get("topic_title") or grp["name"])
        step_items.append({
            "id": id_reg.claim(f"sb_guide_step_c{g_idx + 1}"),
            "text": _escape_inline_md(f"审视「{grp['name']}」影响"),
            "detail": _escape_inline_md(
                f"共涉及 {len(grp['items'])} 项偏差，首项：{first_topic}。"
            ),
            "target": {"diagram": diag_id, "node": comp_node_ids[g_idx]},
        })
    step_items.append({
        "id": id_reg.claim("sb_guide_step_end"),
        "text": "在下方清单一键三选一拍板",
        "detail": _escape_inline_md(
            f"共 {len(human_entries)} 项需人类裁决；放行理由与规则目标已自动预填，单击选项即可解锁提交。"
        ),
        "target": {"diagram": diag_id, "node": decision_id},
    })

    spec = {
        "schema_version": 2,
        "diagram_type": "workflow",
        "meta": {
            "title": "编码后偏差与影响范围定位",
            "output": f"{diag_id}.html",
            "feedback_links": False,
            "legend": {"mode": "hidden"},
        },
        "lanes": lanes,
        "nodes": nodes,
        "edges": edges,
    }
    return {
        "id": pid,
        "title": "编码后偏差与影响范围定位",
        "span": 12,
        "blocks": [
            {"id": id_reg.claim("sb_guide_steps"), "type": "steps", "items": step_items},
            {
                "id": diag_id,
                "type": "diagram",
                "diagramType": "workflow",
                "spec": spec,
            },
        ],
    }


def _build_stage_b_decision_table_panel(
    id_reg: _IdRegistry,
    human_entries: list[dict],
) -> dict:
    """构造 Stage-B 原生满宽 comparison 决策清单面板（第 4 列拍板控件由增强层注入）。"""
    pid = id_reg.claim("stage_b_decision_table", preferred=_STAGE_B_TABLE_PANEL_ID)
    rows: list[dict] = []
    for idx, entry in enumerate(human_entries):
        cid = str(entry.get("id") or f"ce_{idx + 1}")
        rows.append({
            "id": id_reg.claim(f"sb_row_{idx + 1}_{cid}"),
            "label": _escape_inline_md(str(entry.get("topic_title") or "待确认偏差")),
            "cells": [
                {"text": _escape_inline_md(str(entry.get("expected_text") or "")), "assessment": "good", "verdict": "预期"},
                {"text": _escape_inline_md(str(entry.get("observed_text") or "")), "assessment": "caution", "verdict": "实测"},
            ],
        })
    return {
        "id": pid,
        "title": "待拍板决策清单",
        "span": 12,
        "blocks": [
            {
                "id": id_reg.claim("tbl_stage_b_decisions"),
                "type": "comparison",
                "labelColumn": "偏差议题",
                "columns": ["原定设计预期", "当前实测表现"],
                "rows": rows,
            },
        ],
    }


def _build_model_binding_panel(id_reg: _IdRegistry, mb: dict) -> dict:
    """将 plan.model_binding 投影为非单元绑定摘要面板（不影响既有审阅单元双射）。"""
    base_rev = str(mb.get("base_revision") or "").strip()
    target_rev = str(mb.get("target_revision") or "").strip()
    selected = str(mb.get("selected_candidate") or "").strip()
    delta_digest = str(mb.get("delta_digest") or "").strip()
    model_delta = mb.get("model_delta") if isinstance(mb.get("model_delta"), dict) else {}
    decisions = mb.get("high_level_decisions") if isinstance(mb.get("high_level_decisions"), list) else []
    confirmed = mb.get("confirmed_targets") if isinstance(mb.get("confirmed_targets"), dict) else {}

    ops = model_delta.get("operations") if isinstance(model_delta.get("operations"), list) else []
    if ops:
        delta_desc = f"共 {len(ops)} 项增量操作"
    elif isinstance(model_delta.get("summary"), dict):
        s = model_delta["summary"]
        delta_desc = (
            f"变更 {int(s.get('changed_count', 0))} 项"
            f"（增 {int(s.get('added_count', 0))} / 改 {int(s.get('modified_count', 0))} / 删 {int(s.get('removed_count', 0))}）"
        )
    elif model_delta:
        delta_desc = f"含 {len(model_delta)} 个增量摘要键"
    else:
        delta_desc = "无增量操作"

    entries = [
        {"key": "基线模型修订", "value": _clean_text(base_rev[:12] + (" (" + base_rev + ")" if len(base_rev) > 12 else ""), "未声明")},
        {"key": "选定候选方案", "value": _clean_text(selected, "未选定候选")},
        {"key": "目标模型修订", "value": _clean_text(target_rev[:12] + (" (" + target_rev + ")" if len(target_rev) > 12 else ""), "未声明")},
        {"key": "增量摘要", "value": f"{delta_desc} · digest: {_clean_text(delta_digest[:16], '-')}"},
        {"key": "高层决策绑定", "value": f"{len(decisions)} 项已绑定，{len(confirmed)} 项局部已确认"},
    ]
    blocks: list[dict] = [{"id": id_reg.claim("mb_facts"), "type": "facts", "entries": entries}]
    if decisions:
        items = [
            f"[{_clean_text(d.get('id'), 'DEC')}] {_clean_text(d.get('title'), '-')} → {_clean_text(d.get('choice'), '-')}"
            for d in decisions[:12]
            if isinstance(d, dict)
        ]
        if items:
            blocks.append({"id": id_reg.claim("mb_decisions"), "type": "list", "ordered": False, "items": items})

    return {
        "id": id_reg.claim("panel_model_binding", preferred="panel-model-binding"),
        "title": "项目模型绑定摘要",
        "span": 12,
        "blocks": blocks,
    }


def _build_explainer_doc(
    plan: dict,
    proj: dict,
    lock_info: dict,
    orders: list,
    git_diff: dict,
    stage_b: dict,
    truth_envelope: dict,
    active_fb: dict | None,
) -> tuple[dict, dict[str, str], list[dict], dict[str, str], list[dict]]:
    """构造四幕规范化 Archify Explainer JSON，同时返回 panel_to_unit、stage_b_ces、act_tags 与 ordered_adr_rows。"""
    id_reg = _IdRegistry(_ARCHIFY_RESERVED_IDS)
    panel_to_unit: dict[str, str] = {}
    act_tags: dict[str, str] = {}
    panels: list[dict] = []

    bijection = proj.get("unit_bijection_map") or {}
    norm = plan_ir.normalize_plan(plan)
    units = plan_ir.derive_review_units(norm)
    units_by_id = {u["unit_id"]: u for u in units}
    brief = proj.get("executive_brief")
    if not isinstance(brief, dict):
        brief = plan_ir.build_executive_brief_projection(norm)
    is_explicit_brief = brief.get("source_mode") == "explicit"

    def _claim_unit_panel(uid: str, fallback_slug: str) -> str:
        preferred = (bijection.get(uid) or {}).get("panel_id") or plan_ir.safe_archify_id(fallback_slug)
        pid = id_reg.claim(fallback_slug, preferred=preferred)
        panel_to_unit[pid] = uid
        return pid

    # 1. Stage-B 硬阻断置顶（不挂 waive，不挂 ruling-<HB_ID>）
    hard_blocks = stage_b.get("hard_blocks") or []
    if hard_blocks:
        hb_pid = id_reg.claim("stage_b_hard_blocks", preferred="stage-b-hard-blocks")
        hb_blocks: list[dict] = [
            {
                "id": id_reg.claim("hb_callout"),
                "type": "callout",
                "level": "warning",
                "title": "HARD CALIBRATION BLOCK",
                "text": "检测到硬校准阻断项，严禁豁免（waive），须修复校准缺陷后重跑 Stage-B。",
            }
        ]
        hb_entries = []
        for hb in hard_blocks:
            hb_id = str(hb["id"])
            val_parts = [f"HARD CALIBRATION BLOCK | code: {_clean_text(hb['code'])}"]
            if hb.get("location"):
                val_parts.append(f"位置: {_clean_text(hb['location'])}")
            val_parts.append(f"说明: {_clean_text(hb.get('message') or '')}")
            if hb.get("detail"):
                val_parts.append(f"明细: {_clean_text(hb['detail'])}")
            hb_entries.append({"key": _clamp_short(hb_id, "HB"), "value": "\n".join(val_parts)})
        hb_blocks.append({"id": id_reg.claim("hb_facts"), "type": "facts", "entries": hb_entries})
        panels.append({
            "id": hb_pid,
            "title": _clamp_short(f"Stage-B 硬校准阻断（{len(hard_blocks)} 项）", "Stage-B 硬校准阻断"),
            "span": 12,
            "blocks": hb_blocks,
        })

    # 2. Stage-B 需人类拍板的软反例：单源投影为原生 .guided 影响定位图 + 原生满宽 comparison 拍板表
    # （escalation != "human" 的工程自闭环项不进入主视口，统一退入页尾契约附录）
    human_ces, _engineering_ces = _split_stage_b_ces(stage_b)
    stage_b_ces: list[dict] = []
    if human_ces:
        human_entries = [_humanize_stage_b_ce(ce, norm, brief) for ce in human_ces]
        panels.append(_build_stage_b_impact_guide_panel(id_reg, human_entries))
        panels.append(_build_stage_b_decision_table_panel(id_reg, human_entries))
        stage_b_ces = list(human_ces)

    # 3. 未决 Stage-A 批注历史回显（存在同哈希 feedback.json 时置顶警示）
    if active_fb and active_fb.get("items"):
        fb_pid = id_reg.claim("pending_feedback_history", preferred="pending-feedback-history")
        fb_items = []
        for it in active_fb["items"]:
            if not isinstance(it, dict):
                continue
            fb_items.append(
                f"[{_clean_text(it.get('id'), 'FB')}] 单元 {_clean_text(it.get('unit_id'), '-')} | "
                f"引文: {_clean_text(it.get('quote'), '-')} | 批注: {_clean_text(it.get('body'), '-')}"
            )
        if fb_items:
            panels.append({
                "id": fb_pid,
                "title": f"未决人类批注（{len(fb_items)} 条，阻断签字）",
                "span": 12,
                "blocks": [
                    {
                        "id": id_reg.claim("fb_callout"),
                        "type": "callout",
                        "level": "warning",
                        "title": "FEEDBACK_PENDING",
                        "text": "当前计划哈希存在未决 Stage-A 批注，需修订计划并重新进入审阅后方可签字。",
                    },
                    {"id": id_reg.claim("fb_list"), "type": "list", "ordered": False, "items": fb_items},
                ],
            })

    # 4. 第二幕：高层架构全景（严格 1 steps + 1 紧凑概念 architecture diagram，无 facts/table）
    arch_uid = "unit:architecture:diff"
    if arch_uid in units_by_id:
        arch_pid = _claim_unit_panel(arch_uid, "panel_unit_architecture_diff")
    else:
        arch_pid = id_reg.claim("act_2_architecture", preferred="act-2-architecture")
    act_tags[arch_pid] = "act-2-architecture"

    arch_diag_id = id_reg.claim("diag_arch_brief")
    implicit_edges = proj.get("implicit_edges") or []
    compact_arch_spec, arch_step_specs = _build_compact_arch_spec(
        norm=norm,
        brief=brief,
        diag_id=arch_diag_id,
        implicit_edges=implicit_edges,
    )
    arch_step_items = [
        {
            "id": id_reg.claim(f"arch_step_{idx + 1}"),
            "text": item["text"],
            "detail": item["detail"],
            "target": item["target"],
        }
        for idx, item in enumerate(arch_step_specs)
    ]
    panels.append({
        "id": arch_pid,
        "title": "高层架构全景",
        "span": 12,
        "blocks": [
            {"id": id_reg.claim("arch_steps"), "type": "steps", "items": arch_step_items},
            {
                "id": arch_diag_id,
                "type": "diagram",
                "diagramType": "architecture",
                "spec": compact_arch_spec,
            },
        ],
    })

    # 5. 第三幕：核心算法与关键机制（严格 1 steps + 1 竖向多泳道 workflow 图，无 comparison/三态表）
    claimed_uids = set(panel_to_unit.values())
    alg_items: list[tuple[dict, bool]] = []
    for alg in brief.get("core_algorithms") or []:
        if isinstance(alg, dict):
            alg_items.append((alg, is_explicit_brief))
    supp_map = brief.get("supplementary_mechanisms") if isinstance(brief.get("supplementary_mechanisms"), dict) else {}
    alg_covered_uids = {str(a.get("unit_id") or "") for a, _ in alg_items}
    for u in units:
        if u["kind"] not in ("sequence", "state_machine", "algorithm"):
            continue
        uid = u["unit_id"]
        if uid in alg_covered_uids:
            continue
        if uid in supp_map and isinstance(supp_map[uid], dict):
            alg_items.append((supp_map[uid], False))
            alg_covered_uids.add(uid)
        else:
            alg_items.append((
                {
                    "id": u["unit_id"],
                    "unit_id": uid,
                    "title": _clean_brief_plain(u.get("title") or uid, limit=48, fallback="核心机制"),
                    "preconditions": "进入既定审阅机制与前置边界条件",
                    "core_mechanics": [_clean_brief_plain(u.get("impact_hint") or u.get("title") or "", limit=90, fallback="执行核心机制并校验边界")],
                    "invariants": "保持状态一致与契约闭合",
                },
                False,
            ))
            alg_covered_uids.add(uid)
    for supp_uid, supp_alg in supp_map.items():
        if len(alg_items) >= 3:
            break
        if supp_uid not in alg_covered_uids and isinstance(supp_alg, dict):
            alg_items.append((supp_alg, False))
            alg_covered_uids.add(supp_uid)

    if not alg_items:
        alg_items.append((
            {
                "id": "ALG-CORE-DEFAULT",
                "unit_id": "",
                "title": "核心机制与边界不变量",
                "preconditions": "接收变更输入并核对既定边界条件",
                "core_mechanics": [_clean_brief_plain((brief.get("background_and_goals") or {}).get("goal") or "收口核心变更目标", limit=90)],
                "invariants": "变更后外部契约闭合且无未声明副作用",
            },
            False,
        ))

    first_act3_pid = ""
    for a_idx, (alg, preserve_explicit) in enumerate(alg_items):
        raw_uid = str(alg.get("unit_id") or "")
        alg_slug = str(alg.get("id") or f"alg_{a_idx + 1}")
        if raw_uid and raw_uid in units_by_id and raw_uid not in claimed_uids:
            pid = _claim_unit_panel(raw_uid, f"panel_{raw_uid}")
            claimed_uids.add(raw_uid)
        else:
            pid = id_reg.claim(f"panel_alg_{alg_slug}")
        if not first_act3_pid:
            first_act3_pid = pid
            act_tags[pid] = "act-3-algorithms"

        raw_title = str(alg.get("title") or "核心裁决机制")
        panel_title = (
            _clamp_short(_strip_main_viewport_noise(_sanitize_display_text(raw_title), strip_transitions=False), "核心裁决机制")
            if preserve_explicit
            else _clean_brief_plain(raw_title, limit=48, fallback="核心裁决机制")
        )
        diag_id = id_reg.claim(f"diag_alg_{alg_slug}")
        d_type, d_spec, alg_step_specs = _build_algorithm_diagram_spec(
            alg=alg,
            diag_id=diag_id,
            title=panel_title,
            preserve_explicit_text=preserve_explicit,
        )
        step_items = [
            {
                "id": id_reg.claim(f"alg_step_{a_idx + 1}_{s_idx + 1}"),
                "text": item["text"],
                "detail": item["detail"],
                "target": item["target"],
            }
            for s_idx, item in enumerate(alg_step_specs)
        ]
        panels.append({
            "id": pid,
            "title": panel_title,
            "span": 12,
            "blocks": [
                {"id": id_reg.claim(f"alg_steps_{a_idx + 1}"), "type": "steps", "items": step_items},
                {
                    "id": diag_id,
                    "type": "diagram",
                    "diagramType": d_type,
                    "spec": d_spec,
                },
            ],
        })

    # 6. 第四幕：关键方案取舍与外部影响（回归单张满宽 Archify 原生 comparison 对比表）
    tradeoffs_pid = id_reg.claim("panel_tradeoffs_impact", preferred=_TRADEOFFS_PANEL_ID)
    act_tags[tradeoffs_pid] = "act-4-tradeoffs"
    ordered_adr_rows = sorted(
        [t for t in _build_tradeoffs_rows(norm, brief, units) if isinstance(t, dict)],
        key=lambda item: (0 if item.get("high_risk") else 1),
    )
    comparison_rows: list[dict] = []
    for idx, row in enumerate(ordered_adr_rows):
        adr_id = str(row.get("adr_id") or f"ADR-{idx + 1}")
        topic = _clean_brief_plain(row.get("topic") or adr_id, fallback=adr_id)
        chosen = _clean_brief_plain(row.get("chosen"), fallback="采纳既定方案")
        rejected = _clean_brief_plain(row.get("rejected"), fallback="未声明否定备选")
        impact = _clean_brief_plain(row.get("impact"), fallback="限定在既定模块边界")
        comparison_rows.append({
            "id": id_reg.claim(f"tr_row_{idx + 1}_{adr_id}"),
            "label": _escape_inline_md(topic),
            "cells": [
                {"text": _escape_inline_md(chosen), "assessment": "good", "verdict": "采纳"},
                {"text": _escape_inline_md(rejected), "assessment": "bad", "verdict": "淘汰"},
                {"text": _escape_inline_md(impact), "assessment": "caution", "verdict": "影响"},
            ],
        })
    if not comparison_rows:
        comparison_rows.append({
            "id": id_reg.claim("tr_row_empty"),
            "label": "默认边界",
            "cells": [
                {"text": "延续既有核心契约边界", "assessment": "good", "verdict": "采纳"},
                {"text": "当前计划未声明淘汰备选", "assessment": "neutral", "verdict": "无"},
                {"text": "影响限定在已声明模块内", "assessment": "caution", "verdict": "影响"},
            ],
        })
    panels.append({
        "id": tradeoffs_pid,
        "title": "关键方案取舍与外部影响",
        "span": 12,
        "blocks": [
            {
                "id": id_reg.claim("tbl_tradeoffs_impact"),
                "type": "comparison",
                "labelColumn": "决策议题",
                "columns": ["采纳方案", "放弃方案与短板", "外部影响与边界"],
                "rows": comparison_rows,
            },
        ],
    })

    # 6b. 若计划显式绑定了持久化项目模型（model_binding），追加非单元绑定摘要面板（旧计划零改动）
    model_binding = plan_ir.plan_model_binding_of(norm)
    if model_binding is not None:
        panels.append(_build_model_binding_panel(id_reg, model_binding))

    sources = [
        {"id": id_reg.claim("src_plan_json"), "title": f"plan.json ({norm.get('change', '')})", "path": "plan.json"},
    ]
    if _is_stage_b_active(stage_b):
        sources.append({
            "id": id_reg.claim("src_counterexamples"),
            "title": ".osmp/counterexamples.json",
            "path": ".osmp/counterexamples.json",
        })

    doc = {
        "schema_version": 1,
        "diagram_type": "explainer",
        "meta": {
            "id": id_reg.claim(f"review_{norm.get('change', 'plan')}"),
            "title": _clamp_short(f"OSMP 审阅控制台：{norm.get('change', '')}", "OSMP 审阅控制台"),
            "locale": "zh-CN",
            "style": "clean",
            "feedback_links": False,
        },
        "answer": _build_answer_section(norm, proj, lock_info, orders, stage_b, truth_envelope),
        "panels": panels,
        "sources": sources,
    }
    return doc, panel_to_unit, stage_b_ces, act_tags, ordered_adr_rows


# ---------------------------------------------------------------------------
# OSMP Decision Dock 注入层（单文件离线 + 127.0.0.1 双模兼容）
# ---------------------------------------------------------------------------

_DOCK_CSS = """
<style id="osmp-dock-styles">
  body { padding-top: 52px !important; }
  #osmp-decision-bar {
    position: fixed; top: 0; left: 0; right: 0; z-index: 9000;
    min-height: 44px; display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
    padding: 6px 14px; background: rgba(248, 250, 252, 0.96);
    border-bottom: 1px solid #cbd5e1; color: #0f172a;
    font: 500 12px/1.3 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    backdrop-filter: blur(8px);
  }
  [data-theme="dark"] #osmp-decision-bar {
    background: rgba(15, 23, 42, 0.95); border-bottom-color: #334155; color: #f1f5f9;
  }
  .osmp-status-pill {
    display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 999px;
    font-weight: 700; font-size: 11px; letter-spacing: 0.03em;
    border: 1px solid #94a3b8; background: #e2e8f0; color: #0f172a;
  }
  .osmp-status-SIGNED { background: #dcfce7; border-color: #16a34a; color: #166534; }
  .osmp-status-DRIFTED { background: #fee2e2; border-color: #dc2626; color: #991b1b; }
  .osmp-status-UNSIGNED { background: #fef3c7; border-color: #d97706; color: #92400e; }
  .osmp-status-STAGE-B { background: #fae8ff; border-color: #a21caf; color: #86198f; }
  .osmp-jump-list { display: flex; flex-wrap: wrap; gap: 4px; flex: 1 1 auto; min-width: 0; }
  .osmp-jump-chip, .osmp-bar-btn, .osmp-note-btn {
    border: 1px solid #cbd5e1; background: #ffffff; color: #1e293b;
    border-radius: 6px; padding: 3px 8px; font-size: 11px; cursor: pointer;
  }
  [data-theme="dark"] .osmp-jump-chip,
  [data-theme="dark"] .osmp-bar-btn,
  [data-theme="dark"] .osmp-note-btn {
    background: #1e293b; border-color: #475569; color: #e2e8f0;
  }
  .osmp-jump-chip.is-approved { border-color: #16a34a; background: #dcfce7; color: #166534; }
  .osmp-jump-chip.is-noted { border-color: #d97706; background: #fef3c7; color: #92400e; }
  .osmp-primary-cta {
    border: 1px solid #1d4ed8; background: #1d4ed8; color: #ffffff;
    border-radius: 6px; padding: 4px 12px; font-size: 12px; font-weight: 600; cursor: pointer;
  }
  .osmp-primary-cta.is-feedback { background: #d97706; border-color: #b45309; color: #ffffff; }
  .osmp-primary-cta.is-signed { background: #15803d; border-color: #166534; color: #ffffff; opacity: 1; }
  .osmp-primary-cta:disabled { opacity: 0.55; cursor: not-allowed; }
  .osmp-primary-cta.is-signed:disabled { opacity: 0.92; cursor: default; }
  #osmp-stale-banner {
    position: fixed; top: 44px; left: 0; right: 0; z-index: 8999;
    padding: 8px 14px; background: #991b1b; color: #ffffff; font-size: 12px; font-weight: 600;
  }
  .osmp-leaf-amend-notice {
    position: relative; z-index: 8998;
    margin: 6px 14px 10px; padding: 8px 12px; border-radius: 8px;
    border: 1px solid #0ea5e9; background: #e0f2fe; color: #0c4a6e;
    font-size: 14px; line-height: 1.5;
  }
  [data-theme="dark"] .osmp-leaf-amend-notice {
    background: rgba(14, 165, 233, 0.2); border-color: #38bdf8; color: #e0f2fe;
  }
  .osmp-unit-dock {
    display: inline-flex; align-items: center; gap: 6px;
    font-size: 11px; flex-shrink: 0;
  }
  .osmp-unit-toggle {
    display: inline-flex; align-items: center; gap: 4px; cursor: pointer;
    padding: 2px 7px; border-radius: 6px; border: 1px solid #cbd5e1; background: #f8fafc;
  }
  [data-theme="dark"] .osmp-unit-toggle { background: #0f172a; border-color: #475569; color: #f8fafc; }
  .osmp-unit-details {
    margin: 0 var(--panel-pad, 20px) 16px; padding: 8px 10px;
    border: 1px dashed #94a3b8; border-radius: 6px; font-size: 12px;
  }
  .osmp-unit-details summary { cursor: pointer; font-weight: 600; }
  .osmp-unit-details ul { margin: 8px 0 0 18px; padding: 0; }
  .osmp-stage-b-table { width: 100%; border-collapse: collapse; }
  .osmp-stage-b-table th, .osmp-stage-b-table td { vertical-align: top; }
  .osmp-stage-b-box {
    margin: 0; padding: 6px 8px;
    border: 1px solid #d8b4fe; border-radius: 8px;
    background: rgba(250, 232, 255, 0.25); font-size: 12px; min-width: 240px;
  }
  [data-theme="dark"] .osmp-stage-b-box {
    border-color: #86198f; background: rgba(134, 25, 143, 0.14);
  }
  .osmp-ruling-choices { display: flex; flex-direction: column; gap: 6px; margin-bottom: 6px; }
  .osmp-ruling-pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 10px; border-radius: 999px;
    border: 1px solid #cbd5e1; background: #ffffff; color: #0f172a;
    cursor: pointer; font-weight: 500; line-height: 1.3;
  }
  [data-theme="dark"] .osmp-ruling-pill {
    background: #0f172a; border-color: #475569; color: #e2e8f0;
  }
  .osmp-ruling-pill input[type="radio"] { margin: 0; }
  .osmp-ruling-pill.is-reject:has(input:checked) {
    border-color: #dc2626; background: #fee2e2; color: #991b1b; font-weight: 600;
  }
  .osmp-ruling-pill.is-waive:has(input:checked) {
    border-color: #16a34a; background: #dcfce7; color: #166534; font-weight: 600;
  }
  .osmp-ruling-pill.is-law:has(input:checked) {
    border-color: #2563eb; background: #dbeafe; color: #1e40af; font-weight: 600;
  }
  details.osmp-ruling-advanced {
    margin-top: 4px; padding-top: 4px; border-top: 1px dashed #cbd5e1; font-size: 11px;
  }
  [data-theme="dark"] details.osmp-ruling-advanced { border-top-color: #475569; }
  details.osmp-ruling-advanced > summary { cursor: pointer; color: #475569; font-weight: 500; }
  [data-theme="dark"] details.osmp-ruling-advanced > summary { color: #cbd5e1; }
  .osmp-ruling-extra { display: flex; flex-direction: column; gap: 6px; margin-top: 6px; }
  .osmp-ruling-extra input, .osmp-ruling-extra select, .osmp-ruling-extra textarea {
    width: 100%; box-sizing: border-box;
    font: inherit; padding: 4px 6px; border: 1px solid #94a3b8; border-radius: 4px; background: #ffffff; color: #0f172a;
  }
  [data-theme="dark"] .osmp-ruling-extra input,
  [data-theme="dark"] .osmp-ruling-extra select,
  [data-theme="dark"] .osmp-ruling-extra textarea {
    background: #0f172a; border-color: #475569; color: #e2e8f0;
  }
  details.osmp-legend-bar {
    margin: 18px auto 28px; max-width: 1200px; padding: 8px 14px;
    border: 1px solid #cbd5e1; border-radius: 8px; font-size: 11px;
    background: rgba(248, 250, 252, 0.7);
  }
  [data-theme="dark"] details.osmp-legend-bar {
    background: rgba(15, 23, 42, 0.65); border-color: #334155; color: #cbd5e1;
  }
  details.osmp-legend-bar > summary { cursor: pointer; font-weight: 600; }
  .osmp-legend-inner {
    margin-top: 8px; display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
  }
  .osmp-legend-inner[hidden] { display: none !important; }
  .osmp-legend-inner code {
    width: 100%; display: block; margin-top: 4px; padding: 6px 8px; border-radius: 6px;
    background: rgba(148, 163, 184, 0.14); word-break: break-all;
    font: 11px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  details.osmp-full-why {
    margin-top: 8px; padding: 6px 10px; border-top: 1px dashed #cbd5e1; font-size: 12px;
  }
  details.osmp-full-why > summary { cursor: pointer; font-weight: 600; color: #475569; }
  [data-theme="dark"] details.osmp-full-why > summary { color: #94a3b8; }
    details.osmp-full-why > p { margin: 6px 0 0; line-height: 1.55; }
  .ask-button, .js .ask-button.interactive, .ask-floating, [data-follow-up-ui], #explainer-follow-up-dialog, .follow-up-bar, [aria-controls^="explainer-follow-up-"], .follow-up-controls, .ask-dialog { display: none !important; }
  .table-scroll { width: 100%; overflow-x: auto; }
  .osmp-tradeoffs-table { width: 100%; border-collapse: collapse; }
  .osmp-tradeoffs-table th, .osmp-tradeoffs-table td { vertical-align: top; white-space: normal; overflow-wrap: anywhere; word-break: break-word; }
  .osmp-tradeoffs-table .osmp-unit-notes { margin: 6px 0 0; }
  tr.osmp-tradeoff-row.osmp-focused { outline: 2px solid #2563eb; outline-offset: -1px; background: rgba(37, 99, 235, 0.08); }
  details.osmp-contract-appendix {
    margin: 24px auto 14px; max-width: 1200px; padding: 10px 14px;
    border: 1px solid #94a3b8; border-radius: 10px;
    background: rgba(248, 250, 252, 0.85); font-size: 12px; line-height: 1.5;
  }
  [data-theme="dark"] details.osmp-contract-appendix {
    background: rgba(15, 23, 42, 0.78); border-color: #475569; color: #e2e8f0;
  }
  details.osmp-contract-appendix > summary { cursor: pointer; font-weight: 700; font-size: 13px; }
  .osmp-appendix-section { margin-top: 16px; padding-top: 12px; border-top: 1px dashed #cbd5e1; }
  [data-theme="dark"] .osmp-appendix-section { border-top-color: #334155; }
  .osmp-appendix-section h3 { margin: 0 0 8px; font-size: 13px; }
  .osmp-appendix-table { width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 10px; }
  .osmp-appendix-table th, .osmp-appendix-table td {
    padding: 6px 8px; border: 1px solid #cbd5e1; vertical-align: top; text-align: left; word-break: break-word;
  }
  [data-theme="dark"] .osmp-appendix-table th,
  [data-theme="dark"] .osmp-appendix-table td { border-color: #334155; }
  .osmp-diff-file { margin-bottom: 12px; border: 1px solid #cbd5e1; border-radius: 6px; overflow: hidden; }
  .osmp-diff-header { padding: 5px 10px; background: rgba(148, 163, 184, 0.16); font-weight: 600; font-size: 12px; }
  .osmp-diff-pre {
    margin: 0; padding: 8px 10px; overflow-x: auto;
    font: 11px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; white-space: pre;
  }
  .osmp-pill {
    display: inline-block; padding: 1px 5px; border-radius: 4px; font-size: 10px; font-weight: 700;
    background: #e2e8f0; color: #0f172a; margin-right: 4px;
  }
  [data-theme="dark"] .osmp-pill { background: #334155; color: #f8fafc; }
  .osmp-note-chip {
    display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px;
    margin: 2px 6px 2px 0; padding: 2px 6px; border-radius: 6px;
    border: 1px solid #d97706; background: #fef3c7; color: #92400e; font-size: 11px;
  }
  [data-theme="dark"] .osmp-note-chip { background: rgba(180, 83, 9, 0.25); color: #fde68a; border-color: #d97706; }
  .osmp-note-edit, .osmp-note-del {
    border: 1px solid rgba(146, 64, 14, 0.35); background: transparent; color: inherit;
    border-radius: 4px; padding: 0 4px; font-size: 11px; cursor: pointer; line-height: 1.4;
  }
  .osmp-note-del { font-weight: 700; }
  .op-add { color: #166534; background: #dcfce7; padding: 1px 5px; border-radius: 4px; font-weight: 600; }
  .op-modify { color: #92400e; background: #fef3c7; padding: 1px 5px; border-radius: 4px; font-weight: 600; }
  .op-remove { color: #991b1b; background: #fee2e2; padding: 1px 5px; border-radius: 4px; font-weight: 600; }
  .op-keep { color: #334155; background: #e2e8f0; padding: 1px 5px; border-radius: 4px; font-weight: 600; }
  section.panel.osmp-focused { outline: 2px solid #2563eb; outline-offset: 2px; }
  #osmp-delta-dialog { width: min(96vw, 1360px); height: min(90vh, 880px); padding: 0; border: 1px solid #475569; border-radius: 10px; }
  #osmp-delta-dialog header {
    display: flex; align-items: center; justify-content: space-between;
    padding: 8px 12px; border-bottom: 1px solid #cbd5e1; font: 600 13px/1.3 sans-serif;
  }
  #osmp-delta-frame { width: 100%; height: calc(100% - 44px); border: 0; display: block; }
  #osmp-note-dialog { width: min(92vw, 520px); border: 1px solid #475569; border-radius: 10px; padding: 14px; }
  #osmp-note-dialog textarea, #osmp-note-dialog input {
    width: 100%; box-sizing: border-box; margin: 6px 0; padding: 6px 8px;
    border: 1px solid #94a3b8; border-radius: 6px; font: inherit;
  }
  #osmp-cmd-receipt {
    margin: 6px 16px 0; padding: 8px 10px; border: 1px solid #cbd5e1; border-radius: 6px;
    font: 11px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace; word-break: break-all;
  }
  .osmp-unit-notes { margin: 0 var(--panel-pad, 20px) 8px; font-size: 11px; color: #92400e; }
</style>
"""

_DOCK_JS = r"""
<script id="osmp-dock-runtime">
(function () {
  var envEl = document.getElementById("osmp-truth-envelope");
  var dockEl = document.getElementById("osmp-dock-data");
  if (!envEl || !dockEl) return;
  var ENVELOPE = JSON.parse(envEl.textContent || "{}");
  var DOCK = JSON.parse(dockEl.textContent || "{}");
  var LIVE = window.__OSMP_LIVE_REVIEW__ || null;
  var STORAGE_KEY = DOCK.storage_namespace || ("osmp:v3:" + (DOCK.change || "plan"));

  var state = { approved: {}, notes: [], rulings: {}, focusIdx: 0, stale: false, signed: DOCK.status === "SIGNED" };
  try {
    var saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    if (saved && typeof saved === "object") {
      state.approved = saved.approved || {};
      state.notes = Array.isArray(saved.notes) ? saved.notes : [];
      state.rulings = saved.rulings || {};
    }
  } catch (_e) {}

  function saveState() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        approved: state.approved,
        notes: state.notes,
        rulings: state.rulings
      }));
    } catch (_e) {}
  }

  function shSingleQuote(s) {
    return "'" + String(s).replace(/'/g, "'\"'\"'") + "'";
  }

  function copyWithFallback(text) {
    var receipt = document.getElementById("osmp-cmd-receipt");
    if (receipt) {
      receipt.hidden = false;
      var code = receipt.querySelector("code");
      if (code) code.textContent = text;
    }
    var done = false;
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      done = document.execCommand("copy");
      document.body.removeChild(ta);
    } catch (_e) {}
    if (!done && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).catch(function () {});
    }
    return done;
  }

  function unitIds() {
    return (DOCK.units || []).map(function (u) { return u.unit_id; });
  }

  function approvedUnitList() {
    return unitIds().filter(function (uid) { return !!state.approved[uid]; });
  }

  function isStageB() {
    return !!(DOCK.stage_b && DOCK.stage_b.present && (DOCK.stage_b.counterexamples || []).length > 0);
  }

  function findStageBField(cid, field) {
    var nodes = document.querySelectorAll("input[data-ce-id], select[data-ce-id], textarea[data-ce-id]");
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      if (el.getAttribute("data-ce-id") === cid && el.getAttribute("data-field") === field) {
        return el;
      }
    }
    return null;
  }

  function resolveStageBFieldVal(rec, cid, field, fallbackVal) {
    if (rec && Object.prototype.hasOwnProperty.call(rec, field) && rec[field] !== undefined) {
      return String(rec[field]);
    }
    var el = findStageBField(cid, field);
    if (el && el.value !== undefined) return String(el.value);
    return String(fallbackVal || "");
  }

  function collectStageBRulings() {
    var ces = (DOCK.stage_b && DOCK.stage_b.counterexamples) || [];
    var out = [];
    var missing = 0;
    ces.forEach(function (ce) {
      var cid = ce.id;
      var rec = state.rulings[cid] || {};
      var action = rec.action || "";
      if (!action) { missing += 1; return; }
      if (action === "waive") {
        var reasonVal = resolveStageBFieldVal(rec, cid, "reason", ce.default_reason).trim();
        if (!reasonVal) { missing += 1; return; }
        out.push({ counterexample_id: cid, decision: "waive", reason: reasonVal });
      } else if (action === "fold_as_law") {
        var lawTargetVal = resolveStageBFieldVal(rec, cid, "law_target", ce.default_law_target).trim();
        if (!lawTargetVal) { missing += 1; return; }
        var lawKindVal = resolveStageBFieldVal(rec, cid, "law_kind", ce.default_law_kind || "entry_assertion").trim() || "entry_assertion";
        out.push({
          counterexample_id: cid,
          decision: "fold_as_law",
          law_kind: lawKindVal,
          law_target: lawTargetVal
        });
      } else {
        var rawNote = Object.prototype.hasOwnProperty.call(rec, "notes") ? rec.notes : rec.note;
        if (rawNote === undefined) {
          var noteEl = findStageBField(cid, "notes") || findStageBField(cid, "note");
          rawNote = noteEl ? noteEl.value : "";
        }
        var noteText = String(rawNote || "").trim();
        var noteList = noteText ? [noteText] : [];
        out.push({ counterexample_id: cid, decision: "reject", notes: noteList });
      }
    });
    return { rulings: out, missing: missing };
  }

  function syncStageBControls() {
    var nodes = document.querySelectorAll("input[data-ce-id], select[data-ce-id], textarea[data-ce-id]");
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      var cid = el.getAttribute("data-ce-id");
      var field = el.getAttribute("data-field");
      var rec = state.rulings[cid];
      if (!rec) continue;
      if (field === "action" && el.type === "radio") {
        el.checked = (rec.action === el.value);
      } else if (field && Object.prototype.hasOwnProperty.call(rec, field) && rec[field] !== undefined) {
        if (document.activeElement !== el && el.value !== String(rec[field])) {
          el.value = String(rec[field]);
        }
      }
    }
  }

  function updateUI() {
    var allUnits = unitIds();
    var approved = approvedUnitList();
    var progressEl = document.getElementById("osmp-progress");
    if (progressEl) progressEl.textContent = approved.length + "/" + allUnits.length + " 已确认";

    var noteCountByUnit = {};
    state.notes.forEach(function (n) {
      noteCountByUnit[n.unit_id] = (noteCountByUnit[n.unit_id] || 0) + 1;
    });

    document.querySelectorAll('input[type="checkbox"][data-unit-id]').forEach(function (cb) {
      var uid = cb.getAttribute("data-unit-id");
      cb.checked = !!state.approved[uid];
    });
    document.querySelectorAll("[data-jump-unit]").forEach(function (btn) {
      var uid = btn.getAttribute("data-jump-unit");
      btn.classList.toggle("is-approved", !!state.approved[uid]);
      btn.classList.toggle("is-noted", (noteCountByUnit[uid] || 0) > 0);
    });
    document.querySelectorAll(".osmp-unit-notes").forEach(function (box) {
      var uid = box.getAttribute("data-notes-for");
      var list = state.notes.filter(function (n) { return n.unit_id === uid; });
      box.textContent = "";
      if (!list.length) return;
      var label = document.createElement("span");
      label.textContent = "批注草稿(" + list.length + "): ";
      box.appendChild(label);
      list.forEach(function (n, i) {
        if (!n.id) n.id = "FB-legacy-" + uid + "-" + i;
        var chip = document.createElement("span");
        chip.className = "osmp-note-chip";
        var txt = document.createElement("span");
        txt.className = "osmp-note-text";
        txt.textContent = String(n.body || "");
        var editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.className = "osmp-note-edit";
        editBtn.setAttribute("data-edit-note", n.id);
        editBtn.textContent = "编辑";
        var delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "osmp-note-del";
        delBtn.setAttribute("data-del-note", n.id);
        delBtn.setAttribute("aria-label", "删除批注");
        delBtn.textContent = "×";
        chip.appendChild(txt);
        chip.appendChild(editBtn);
        chip.appendChild(delBtn);
        box.appendChild(chip);
      });
    });

    var cta = document.getElementById("osmp-primary-cta");
    var signCode = document.getElementById("osmp-sign-cmd-preview");
    if (!cta) return;
    cta.classList.remove("is-feedback", "is-signed");
    if (state.stale) {
      cta.disabled = true;
      cta.textContent = "VIEW_STALE 请重开";
      return;
    }
    if (isStageB()) {
      syncStageBControls();
      var rinfo = collectStageBRulings();
      var totalCe = ((DOCK.stage_b && DOCK.stage_b.counterexamples) || []).length;
      if (progressEl && totalCe > 0) {
        progressEl.textContent = (totalCe - rinfo.missing) + "/" + totalCe + " 已裁决";
      }
      cta.disabled = rinfo.missing > 0;
      cta.textContent = rinfo.missing > 0 ? ("待裁决反例 (" + rinfo.missing + ")") : (LIVE ? "提交反例裁决" : "复制裁决命令");
    } else if (state.notes.length > 0) {
      cta.classList.add("is-feedback");
      cta.disabled = false;
      cta.textContent = LIVE ? ("提交返工批注 (" + state.notes.length + ")") : ("复制批注命令 (" + state.notes.length + ")");
    } else if (state.signed || DOCK.status === "SIGNED") {
      if (progressEl) progressEl.textContent = "已签字锁定 (" + allUnits.length + "/" + allUnits.length + ")";
      if (signCode) signCode.textContent = DOCK.sign_cmd;
      cta.classList.add("is-signed");
      cta.disabled = true;
      cta.textContent = "已签字锁定";
    } else {
      var remain = Math.max(0, allUnits.length - approved.length);
      if (signCode) {
        signCode.textContent = remain === 0
          ? DOCK.sign_cmd
          : (DOCK.sign_cmd_prefix + shSingleQuote("<尚余 " + remain + " 项待勾选解锁>"));
      }
      cta.disabled = remain > 0;
      cta.textContent = remain > 0 ? ("待确认 " + remain + " 项") : (LIVE ? "一键签字锁定" : "复制签字命令");
    }
  }

  function focusPanelByIndex(idx) {
    var allUnits = unitIds();
    if (!allUnits.length) return;
    state.focusIdx = ((idx % allUnits.length) + allUnits.length) % allUnits.length;
    var uid = allUnits[state.focusIdx];
    document.querySelectorAll("section.panel.osmp-focused, tr.osmp-tradeoff-row.osmp-focused").forEach(function (el) { el.classList.remove("osmp-focused"); });
    var target = document.querySelector('section.panel[data-unit-id="' + uid + '"], tr[data-unit-id="' + uid + '"]');
    if (target) {
      target.classList.add("osmp-focused");
      target.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  function nextNoteId() {
    var maxId = 0;
    state.notes.forEach(function (n) {
      var m = /^FB-(\d+)$/.exec(String(n && n.id || ""));
      if (m) maxId = Math.max(maxId, parseInt(m[1], 10) || 0);
    });
    return "FB-" + (maxId + 1);
  }

  function openNoteDialog(uid, preQuote, editNote) {
    var dlg = document.getElementById("osmp-note-dialog");
    if (!dlg) return;
    var targetUid = (editNote && editNote.unit_id) || uid || (unitIds()[state.focusIdx] || "");
    dlg.setAttribute("data-unit-id", targetUid);
    if (editNote && editNote.id) {
      dlg.setAttribute("data-editing-id", editNote.id);
    } else {
      dlg.removeAttribute("data-editing-id");
    }
    var heading = dlg.querySelector("h3");
    if (heading) heading.textContent = editNote ? "编辑原位批注" : "添加原位批注";
    var sel = "";
    try { sel = String(window.getSelection ? window.getSelection() : "").trim(); } catch (_e) {}
    dlg.querySelector("#osmp-note-unit-label").textContent = "单元：" + targetUid;
    dlg.querySelector("#osmp-note-quote").value = editNote ? String(editNote.quote || "") : (preQuote || sel || "");
    dlg.querySelector("#osmp-note-body").value = editNote ? String(editNote.body || "") : "";
    if (dlg.showModal) dlg.showModal();
  }

  function loadDeltaFrame() {
    var frame = document.getElementById("osmp-delta-frame");
    var src = document.getElementById("osmp-delta-gz");
    if (!frame || !src || frame.getAttribute("data-loaded")) return;
    frame.setAttribute("data-loaded", "1");
    if (typeof DecompressionStream !== "function") {
      frame.srcdoc = "<p style='font:14px sans-serif;padding:16px'>当前浏览器不支持 DecompressionStream，请直接打开 .osmp/archify/ARCHITECTURE_DELTA.html</p>";
      return;
    }
    var bin = atob(src.textContent.trim());
    var bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).text().then(function (html) {
      frame.srcdoc = html;
    });
  }

  function handlePrimaryAction() {
    if (state.stale) return;
    if (isStageB()) {
      var rinfo = collectStageBRulings();
      if (rinfo.missing > 0) return;
      var rulingsPayload = { rulings: rinfo.rulings };
      if (LIVE && LIVE.ruleUrl) {
        fetch(LIVE.ruleUrl, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-OSMP-Token": LIVE.token || "" },
          body: JSON.stringify({ token: LIVE.token || "", envelope: ENVELOPE, rulings: rinfo.rulings })
        }).then(function (r) {
          if (r.status === 409) { showStaleBanner("VIEW_STALE: 真源已变更，提交已阻断"); }
          return r.json();
        }).then(function (data) {
          var receipt = document.getElementById("osmp-cmd-receipt");
          if (receipt) { receipt.hidden = false; receipt.querySelector("code").textContent = JSON.stringify(data); }
        }).catch(function () {});
      } else {
        copyWithFallback(DOCK.rule_cmd_prefix + shSingleQuote(JSON.stringify(rulingsPayload)));
      }
      return;
    }

    if (state.notes.length > 0) {
      if (LIVE && LIVE.feedbackUrl) {
        fetch(LIVE.feedbackUrl, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-OSMP-Token": LIVE.token || "" },
          body: JSON.stringify({ token: LIVE.token || "", envelope: ENVELOPE, items: state.notes })
        }).then(function (r) {
          if (r.status === 409) { showStaleBanner("VIEW_STALE: 真源已变更，批注提交已阻断"); }
          return r.json();
        }).then(function (data) {
          var receipt = document.getElementById("osmp-cmd-receipt");
          if (receipt) { receipt.hidden = false; receipt.querySelector("code").textContent = JSON.stringify(data); }
        }).catch(function () {});
      } else {
        copyWithFallback(DOCK.feedback_cmd_prefix + shSingleQuote(JSON.stringify({ items: state.notes })));
      }
      return;
    }

    var approved = approvedUnitList();
    if (approved.length < unitIds().length) return;
    if (LIVE && LIVE.signUrl) {
      fetch(LIVE.signUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-OSMP-Token": LIVE.token || "" },
        body: JSON.stringify({
          token: LIVE.token || "",
          sha256: DOCK.plan_sha256,
          ack: DOCK.ack_digest,
          approved_units: approved,
          envelope: ENVELOPE
        })
      }).then(function (r) {
        if (r.status === 409) { showStaleBanner("VIEW_STALE: 真源已变更，签字已阻断"); }
        return r.json();
      }).then(function (data) {
        var receipt = document.getElementById("osmp-cmd-receipt");
        if (receipt) { receipt.hidden = false; receipt.querySelector("code").textContent = JSON.stringify(data); }
        if (data && data.ok) {
          state.signed = true;
          DOCK.status = "SIGNED";
          var pill = document.getElementById("osmp-status-pill");
          if (pill) { pill.textContent = "SIGNED"; pill.className = "osmp-status-pill osmp-status-SIGNED"; }
          updateUI();
        }
      }).catch(function () {});
    } else {
      copyWithFallback(DOCK.sign_cmd);
    }
  }

  function showStaleBanner(msg) {
    state.stale = true;
    var banner = document.getElementById("osmp-stale-banner");
    if (banner) { banner.hidden = false; banner.textContent = msg; }
    updateUI();
  }

  function envelopeMatches(remote) {
    if (!remote || typeof remote !== "object") return true;
    var keys = ["plan_semantic_sha256", "ack_digest", "base_commit", "probe_sha256", "cand_tree_sha256", "counterexamples_sha256"];
    return keys.every(function (k) { return String(remote[k] || "") === String(ENVELOPE[k] || ""); });
  }

  function pollLiveStatus() {
    if (!LIVE || !LIVE.statusUrl) return;
    fetch(LIVE.statusUrl, { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (data && data.truth_envelope && !envelopeMatches(data.truth_envelope)) {
          showStaleBanner("VIEW_STALE: 磁盘真源 6-Hash 已变化，请重新运行 osmp step / osmp review 刷新控制台。");
        }
      })
      .catch(function () {});
  }

  document.addEventListener("change", function (ev) {
    var t = ev.target;
    if (!t) return;
    if (t.matches && t.matches('input[type="checkbox"][data-unit-id]')) {
      var uid = t.getAttribute("data-unit-id");
      state.approved[uid] = !!t.checked;
      saveState();
      updateUI();
      return;
    }
    if (t.matches && t.matches("input[data-ce-id], select[data-ce-id], textarea[data-ce-id]")) {
      var cid = t.getAttribute("data-ce-id");
      var field = t.getAttribute("data-field");
      state.rulings[cid] = state.rulings[cid] || {};
      state.rulings[cid][field] = t.value;
      saveState();
      updateUI();
    }
  });

  document.addEventListener("input", function (ev) {
    var t = ev.target;
    if (t && t.matches && t.matches("input[data-ce-id], textarea[data-ce-id]")) {
      var cid = t.getAttribute("data-ce-id");
      var field = t.getAttribute("data-field");
      state.rulings[cid] = state.rulings[cid] || {};
      state.rulings[cid][field] = t.value;
      saveState();
      updateUI();
    }
  });

  document.addEventListener("click", function (ev) {
    var t = ev.target;
    if (!t) return;
    var jump = t.closest && t.closest("[data-jump-unit]");
    if (jump) {
      var uid = jump.getAttribute("data-jump-unit");
      var idx = unitIds().indexOf(uid);
      if (idx >= 0) focusPanelByIndex(idx);
      return;
    }
    var noteBtn = t.closest && t.closest("[data-note-unit]");
    if (noteBtn) {
      openNoteDialog(noteBtn.getAttribute("data-note-unit"), "");
      return;
    }
    var editBtn = t.closest && t.closest("[data-edit-note]");
    if (editBtn) {
      var editId = editBtn.getAttribute("data-edit-note");
      var foundNote = state.notes.filter(function (n) { return n && n.id === editId; })[0];
      if (foundNote) openNoteDialog(foundNote.unit_id, foundNote.quote || "", foundNote);
      return;
    }
    var delBtn = t.closest && t.closest("[data-del-note]");
    if (delBtn) {
      var delId = delBtn.getAttribute("data-del-note");
      state.notes = state.notes.filter(function (n) { return !n || n.id !== delId; });
      saveState();
      updateUI();
      return;
    }
    if (t.id === "osmp-primary-cta") { handlePrimaryAction(); return; }
    if (t.id === "osmp-open-delta") {
      var dd = document.getElementById("osmp-delta-dialog");
      if (dd && dd.showModal) dd.showModal();
      loadDeltaFrame();
      return;
    }
    if (t.id === "osmp-close-delta") {
      var dd2 = document.getElementById("osmp-delta-dialog");
      if (dd2 && dd2.close) dd2.close();
      return;
    }
    if (t.id === "osmp-note-save") {
      var dlg = document.getElementById("osmp-note-dialog");
      var body = String(dlg.querySelector("#osmp-note-body").value || "").trim();
      if (!body) return;
      var unit = dlg.getAttribute("data-unit-id") || (unitIds()[0] || "");
      var quote = String(dlg.querySelector("#osmp-note-quote").value || "").trim();
      var editingId = dlg.getAttribute("data-editing-id") || "";
      if (editingId) {
        state.notes.forEach(function (n) {
          if (n && n.id === editingId) {
            n.quote = quote;
            n.body = body;
          }
        });
        dlg.removeAttribute("data-editing-id");
      } else {
        var unitEl = document.querySelector('section.panel[data-unit-id="' + unit + '"], tr[data-unit-id="' + unit + '"]');
        var hostPanel = unitEl ? (unitEl.matches("section.panel") ? unitEl : unitEl.closest("section.panel")) : null;
        state.notes.push({
          id: nextNoteId(),
          unit_id: unit,
          panel_id: hostPanel ? hostPanel.id : "",
          quote: quote,
          body: body
        });
      }
      saveState();
      if (dlg.close) dlg.close();
      updateUI();
      return;
    }
    if (t.id === "osmp-note-cancel") {
      var dlg2 = document.getElementById("osmp-note-dialog");
      if (dlg2) {
        dlg2.removeAttribute("data-editing-id");
        if (dlg2.close) dlg2.close();
      }
      return;
    }
    if (t.id === "osmp-toggle-offline") {
      var ot = document.getElementById("osmp-offline-tools");
      if (ot) {
        ot.open = !ot.open;
        syncOfflineToolsAccessibility();
        if (ot.open) ot.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
      return;
    }
    if (t.id === "osmp-copy-cmd") {
      var pre = document.getElementById("osmp-sign-cmd-preview");
      if (pre) copyWithFallback(pre.textContent || "");
    }
  });

  function syncOfflineToolsAccessibility() {
    var ot = document.getElementById("osmp-offline-tools");
    if (!ot) return;
    var isOpen = !!ot.open;
    var inner = ot.querySelector(".osmp-legend-inner");
    if (inner) inner.hidden = !isOpen;
    var copyBtn = document.getElementById("osmp-copy-cmd");
    if (copyBtn) {
      copyBtn.disabled = !isOpen;
      if (isOpen) {
        copyBtn.removeAttribute("tabindex");
        copyBtn.removeAttribute("aria-hidden");
      } else {
        copyBtn.setAttribute("tabindex", "-1");
        copyBtn.setAttribute("aria-hidden", "true");
      }
    }
  }

  var offlineDetailsEl = document.getElementById("osmp-offline-tools");
  if (offlineDetailsEl) {
    offlineDetailsEl.addEventListener("toggle", syncOfflineToolsAccessibility);
  }

  document.addEventListener("keydown", function (ev) {
    var tag = (ev.target && ev.target.tagName || "").toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
      if ((ev.metaKey || ev.ctrlKey) && ev.key === "Enter") { ev.preventDefault(); handlePrimaryAction(); }
      return;
    }
    if (ev.key === "j" || ev.key === "J") { ev.preventDefault(); focusPanelByIndex(state.focusIdx + 1); }
    else if (ev.key === "k" || ev.key === "K") { ev.preventDefault(); focusPanelByIndex(state.focusIdx - 1); }
    else if (ev.key === " ") {
      if (tag === "BUTTON" || tag === "SUMMARY" || tag === "A") return;
      var allU = unitIds();
      var uid = allU[state.focusIdx];
      if (uid) {
        ev.preventDefault();
        var nextVal = !state.approved[uid];
        state.approved[uid] = nextVal;
        saveState();
        updateUI();
        if (nextVal && allU.length > 1) {
          for (var off = 1; off < allU.length; off++) {
            var candIdx = (state.focusIdx + off) % allU.length;
            if (!state.approved[allU[candIdx]]) {
              focusPanelByIndex(candIdx);
              break;
            }
          }
        }
      }
    } else if (ev.key === "c" || ev.key === "C") {
      ev.preventDefault();
      openNoteDialog(unitIds()[state.focusIdx] || "", "");
    } else if ((ev.metaKey || ev.ctrlKey) && ev.key === "Enter") {
      ev.preventDefault();
      handlePrimaryAction();
    } else if (ev.key === "Escape") {
      ["osmp-delta-dialog", "osmp-note-dialog"].forEach(function (did) {
        var el = document.getElementById(did);
        if (el && el.open && el.close) el.close();
      });
    }
  });

  if (DOCK.feedback_cmd_prefix && LIVE && !LIVE.feedbackUrl) {
    LIVE.feedbackUrl = "/api/feedback";
  }
  syncOfflineToolsAccessibility();
  updateUI();
  pollLiveStatus();
})();
</script>
"""


def _render_stage_b_controls_html(ce: dict) -> str:
    cid = str(ce["id"])
    ecid = _esc(cid)
    default_reason, default_law_kind, default_law_target = _stage_b_prefill_defaults(ce)
    sel_vis = " selected" if default_law_kind == "type_or_visibility" else ""
    sel_entry = " selected" if default_law_kind == "entry_assertion" else ""
    sel_topo = " selected" if default_law_kind == "topology_rule" else ""
    return (
        f'<div class="osmp-stage-b-box" data-ruling-box="{ecid}">'
        f'<div class="osmp-ruling-choices">'
        f'<label class="osmp-ruling-pill is-reject"><input type="radio" name="ruling-{ecid}" value="reject" data-ce-id="{ecid}" data-field="action"> <span>打回修改</span></label>'
        f'<label class="osmp-ruling-pill is-waive"><input type="radio" name="ruling-{ecid}" value="waive" data-ce-id="{ecid}" data-field="action"> <span>符合预期，直接放行</span></label>'
        f'<label class="osmp-ruling-pill is-law"><input type="radio" name="ruling-{ecid}" value="fold_as_law" data-ce-id="{ecid}" data-field="action"> <span>固化为长期防护规则</span></label>'
        f'</div>'
        f'<details class="osmp-ruling-advanced">'
        f'<summary>微调说明或规则参数（已自动预填）</summary>'
        f'<div class="osmp-ruling-extra">'
        f'<input type="text" value="{_esc(default_reason)}" placeholder="放行理由（必填）" data-ce-id="{ecid}" data-field="reason" aria-label="放行理由">'
        f'<select data-ce-id="{ecid}" data-field="law_kind" aria-label="规则类型">'
        f'<option value="type_or_visibility"{sel_vis}>类型或可见性约束</option>'
        f'<option value="entry_assertion"{sel_entry}>入口边界断言</option>'
        f'<option value="topology_rule"{sel_topo}>模块拓扑边界规则</option>'
        f'</select>'
        f'<input type="text" value="{_esc(default_law_target)}" placeholder="防护规则落点（必填）" data-ce-id="{ecid}" data-field="law_target" aria-label="防护规则落点">'
        f'<input type="text" placeholder="可选：补充打回修改意见" data-ce-id="{ecid}" data-field="notes" data-note-ce="{ecid}" aria-label="打回修改意见">'
        f'</div>'
        f'</details>'
        f'</div>'
    )


def _build_tradeoffs_rows(norm: dict, brief: dict, units: list[dict]) -> list[dict]:
    rows: list[dict] = []
    seen_uids: set[str] = set()
    for idx, item in enumerate(brief.get("tradeoffs") or []):
        if not isinstance(item, dict):
            continue
        adr_id = str(item.get("adr_id") or f"ADR-{idx + 1}")
        uid = str(item.get("unit_id") or f"unit:adr:{adr_id}")
        rows.append({
            "adr_id": adr_id,
            "unit_id": uid,
            "high_risk": bool(item.get("high_risk")),
            "topic": str(item.get("topic") or adr_id),
            "chosen": str(item.get("chosen") or "-"),
            "rejected": str(item.get("rejected") or "-"),
            "impact": str(item.get("impact") or "-"),
        })
        seen_uids.add(uid)

    adrs_by_id = {
        str(a.get("id") or ""): a
        for a in (norm.get("adrs") or [])
        if isinstance(a, dict) and str(a.get("id") or "")
    }
    for u in units:
        if u["kind"] != "adr" or u["unit_id"] in seen_uids:
            continue
        adr_id = u["unit_id"].split(":", 2)[-1]
        adr = adrs_by_id.get(adr_id) or {}
        rej_parts = []
        for alt in adr.get("rejected_alternatives") or []:
            if not isinstance(alt, dict):
                continue
            opt = str(alt.get("option") or alt.get("name") or "").strip()
            rsn = str(alt.get("reason") or alt.get("why_rejected") or "").strip()
            if opt and rsn:
                rej_parts.append(f"{opt}（{rsn}）")
            elif opt or rsn:
                rej_parts.append(opt or rsn)
        rows.append({
            "adr_id": adr_id,
            "unit_id": u["unit_id"],
            "high_risk": bool(adr.get("high_risk")),
            "topic": str(adr.get("title") or u.get("title") or adr_id),
            "chosen": str(adr.get("decision") or "-"),
            "rejected": "；".join(rej_parts) or "未声明否定备选",
            "impact": str(adr.get("tradeoff") or u.get("impact_hint") or "-"),
        })
        seen_uids.add(u["unit_id"])
    return rows


def _render_wo_inline_svg(orders: list) -> str:
    if not orders:
        return ""
    by_wave: dict[int, list[dict]] = {}
    for wo in orders:
        by_wave.setdefault(int(wo.get("wave") or 1), []).append(wo)
    waves = sorted(by_wave)
    max_cols = max(len(by_wave[w]) for w in waves)
    box_w, box_h, gap_x, gap_y = 176, 46, 20, 26
    pad_l, pad_t = 82, 18
    svg_w = pad_l + max_cols * box_w + max(0, max_cols - 1) * gap_x + 24
    svg_h = pad_t + len(waves) * box_h + max(0, len(waves) - 1) * gap_y + 18

    coords: dict[str, tuple[float, float]] = {}
    rects: list[str] = []
    labels: list[str] = []
    for r_idx, w in enumerate(waves):
        y = pad_t + r_idx * (box_h + gap_y)
        labels.append(
            f'<text x="12" y="{y + box_h / 2 + 4:.1f}" font-size="11" font-weight="700" fill="#334155">Wave {w}</text>'
        )
        for c_idx, wo in enumerate(by_wave[w]):
            x = pad_l + c_idx * (box_w + gap_x)
            wo_id = str(wo.get("wo_id") or f"WO-{w}-{c_idx + 1}")
            coords[wo_id] = (x + box_w / 2, y + box_h / 2)
            st = str(wo.get("status") or "pending")
            fill = "#dcfce7" if st == "done" else ("#fae8ff" if st == "partial" else "#eff6ff")
            stroke = "#16a34a" if st == "done" else ("#a21caf" if st == "partial" else "#2563eb")
            short_lbl = _esc(_short_wo_label(wo_id))
            sub_lbl = _esc(f"{st} / w={wo.get('weight', 1)}")
            rects.append(
                f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="7" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>'
                f'<text x="{x + 10}" y="{y + 19}" font-size="11" font-weight="600" fill="#0f172a">{short_lbl}</text>'
                f'<text x="{x + 10}" y="{y + 35}" font-size="10" fill="#475569">{sub_lbl}</text>'
            )

    lines_svg: list[str] = []
    for wo in orders:
        dst = str(wo.get("wo_id") or "")
        if dst not in coords:
            continue
        dx, dy = coords[dst]
        for dep in wo.get("depends_on_wos") or []:
            src = str(dep)
            if src not in coords or src == dst:
                continue
            sx, sy = coords[src]
            lines_svg.append(
                f'<line x1="{sx:.1f}" y1="{sy + box_h / 2:.1f}" x2="{dx:.1f}" y2="{dy - box_h / 2:.1f}" '
                f'stroke="#64748b" stroke-width="1.2" marker-end="url(#osmp-wo-arrow)"/>'
            )

    return (
        f'<div class="table-scroll" style="margin-bottom:10px;">'
        f'<svg viewBox="0 0 {svg_w} {svg_h}" width="{svg_w}" height="{svg_h}" role="img" aria-label="波次工单拓扑">'
        f'<defs><marker id="osmp-wo-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        f'<path d="M 0 0 L 10 5 L 0 10 z" fill="#64748b"/></marker></defs>'
        f'{"".join(lines_svg)}{"".join(rects)}{"".join(labels)}'
        f'</svg></div>'
    )


def _render_contract_appendix_html(
    norm: dict,
    proj: dict,
    units: list[dict],
    orders: list,
    git_diff: dict,
    stage_b: dict | None = None,
) -> str:
    """渲染页尾默认折叠（无 open 属性）的底层契约、波次工单与全量 Git Diff 附录。"""
    parts: list[str] = []

    # 1. 完整变更意图原文与审阅单元原始检查点及承载叶映射
    raw_symptom = _extract_raw_symptom(norm) or str(norm.get("why") or "")
    unit_rows: list[str] = []
    for u in units:
        cps = u.get("checkpoints") or []
        cp_list: list[str] = []
        for cp in cps:
            if not isinstance(cp, dict):
                continue
            leaves_txt = ", ".join(str(x) for x in (cp.get("leaves") or [])) or "-"
            cp_list.append(
                f"<li><strong>{_esc_disp(cp.get('title', cp.get('id', '')))}</strong>："
                f"{_esc_disp(cp.get('detail', ''))} <span>（叶：{_esc_disp(leaves_txt)}）</span></li>"
            )
        u_leaves = ", ".join(str(x) for x in (u.get("leaves") or [])) or "-"
        cp_html = f"<ul>{''.join(cp_list)}</ul>" if cp_list else "-"
        adr_row_id = ""
        if u.get("kind") == "adr":
            raw_aid = str(u.get("unit_id") or "").split(":", 2)[-1]
            if raw_aid:
                adr_row_id = f' id="appendix-adr-{_esc(plan_ir.safe_archify_id(raw_aid))}"'
        unit_rows.append(
            f"<tr{adr_row_id}>"
            f"<td><code>{_esc_disp(u.get('unit_id', ''))}</code></td>"
            f"<td>{_esc_disp(u.get('title', ''))}</td>"
            f"<td>{_esc_disp(u_leaves)}</td>"
            f"<td>{cp_html}</td>"
            f"</tr>"
        )
    parts.append(
        '<section class="osmp-appendix-section">'
        '<h3>1. 完整变更意图原文与审阅单元检查点映射</h3>'
        f'<p>{_esc_disp(raw_symptom or "-")}</p>'
        '<div class="table-scroll"><table class="osmp-appendix-table">'
        '<thead><tr><th>单元标识</th><th>标题</th><th>承载叶</th><th>原始检查点</th></tr></thead>'
        f'<tbody>{"".join(unit_rows)}</tbody></table></div>'
        '</section>'
    )

    # 2. 架构全量模块、零截断端口签名、契约边与未声明隐式信道
    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    mod_rows: list[str] = []
    for mod in arch.get("modules") or []:
        if not isinstance(mod, dict):
            continue
        mid = str(mod.get("id") or "")
        mop = str(mod.get("op") or "keep")
        op_cls, badge = _OP_BADGE_META.get(mop, ("op-keep", mop.upper()))
        port_items: list[str] = []
        for port in mod.get("ports") or []:
            if not isinstance(port, dict):
                continue
            p_op = str(port.get("op") or "keep")
            p_cls, p_badge = _OP_BADGE_META.get(p_op, ("op-keep", p_op.upper()))
            brk = ' <span class="op-remove">BREAKING</span>' if port.get("breaking") else ""
            syms = ", ".join(str(s) for s in (port.get("symbols") or []) if s) or "-"
            sig = _esc_disp(port.get("signature") or "-")
            port_items.append(
                f'<li><span class="{p_cls}">{_esc(p_badge)}</span> '
                f'<strong>{_esc_disp(port.get("name", ""))}</strong>{brk} '
                f'| 符号: <code>{_esc_disp(syms)}</code> '
                f'| 签名: <code>{sig}</code></li>'
            )
        ports_html = f"<ul>{''.join(port_items)}</ul>" if port_items else "-"
        mod_row_id = f' id="appendix-mod-{_esc(plan_ir.safe_archify_id(mid))}"' if mid else ""
        mod_rows.append(
            f'<tr{mod_row_id}>'
            f'<td><span class="{op_cls}">{_esc(badge)}</span> <strong>{_esc_disp(mid)}</strong></td>'
            f'<td><code>{_esc_disp(mod.get("path_prefix") or "-")}</code></td>'
            f'<td>{_esc_disp(mod.get("role") or "-")}</td>'
            f'<td>{ports_html}</td>'
            f'</tr>'
        )
    edge_rows: list[str] = []
    for edge in arch.get("edges") or []:
        if not isinstance(edge, dict):
            continue
        eop = str(edge.get("op") or "keep")
        e_cls, e_badge = _OP_BADGE_META.get(eop, ("op-keep", eop.upper()))
        e_leaves = ", ".join(str(x) for x in (edge.get("leaves") or [])) or "-"
        edge_rows.append(
            f'<tr>'
            f'<td><span class="{e_cls}">{_esc(e_badge)}</span> {_esc_disp(edge.get("from", ""))} -&gt; {_esc_disp(edge.get("to", ""))}</td>'
            f'<td>{_esc_disp(edge.get("contract") or "-")}</td>'
            f'<td>{_esc_disp(edge.get("reason") or "-")}</td>'
            f'<td>{_esc_disp(e_leaves)}</td>'
            f'</tr>'
        )
    imp_html = ""
    implicit_edges = proj.get("implicit_edges") or []
    if implicit_edges:
        imp_rows: list[str] = []
        for imp in implicit_edges:
            if not isinstance(imp, dict):
                continue
            writers = ", ".join(str(s) for s in (imp.get("writer_symbols") or [])) or "-"
            readers = ", ".join(str(s) for s in (imp.get("reader_symbols") or [])) or "-"
            imp_rows.append(
                f'<tr>'
                f'<td><code>{_esc_disp(imp.get("channel", ""))}</code></td>'
                f'<td>{_esc_disp(imp.get("kind", ""))}</td>'
                f'<td>{_esc_disp(imp.get("from", ""))} -&gt; {_esc_disp(imp.get("to", ""))}</td>'
                f'<td>写: <code>{_esc_disp(writers)}</code><br/>读: <code>{_esc_disp(readers)}</code></td>'
                f'</tr>'
            )
        imp_html = (
            '<h4>Probe 未声明隐式共享状态信道</h4>'
            '<div class="table-scroll"><table class="osmp-appendix-table">'
            '<thead><tr><th>信道名</th><th>类型</th><th>模块流向</th><th>读写符号</th></tr></thead>'
            f'<tbody>{"".join(imp_rows)}</tbody></table></div>'
        )
    parts.append(
        '<section class="osmp-appendix-section">'
        '<h3>2. 架构全量模块、零截断端口签名、契约边与隐式信道</h3>'
        '<div class="table-scroll"><table class="osmp-appendix-table">'
        '<thead><tr><th>模块</th><th>路径前缀</th><th>职责</th><th>端口签名与符号</th></tr></thead>'
        f'<tbody>{"".join(mod_rows)}</tbody></table></div>'
        '<div class="table-scroll"><table class="osmp-appendix-table">'
        '<thead><tr><th>契约边</th><th>契约</th><th>说明</th><th>承载叶</th></tr></thead>'
        f'<tbody>{"".join(edge_rows)}</tbody></table></div>'
        f'{imp_html}'
        '</section>'
    )

    # 3. 状态主权完整表
    st_rows: list[str] = []
    for st in arch.get("state_ownership") or []:
        if not isinstance(st, dict):
            continue
        sop = str(st.get("op") or "keep")
        s_cls, s_badge = _OP_BADGE_META.get(sop, ("op-keep", sop.upper()))
        kind = str(st.get("kind") or "authority")
        st_rows.append(
            f'<tr>'
            f'<td><span class="{s_cls}">{_esc(s_badge)}</span> <strong>{_esc_disp(st.get("id", ""))}</strong></td>'
            f'<td><code>{_esc_disp(kind)}</code></td>'
            f'<td>{_esc_disp(st.get("owner_module") or "-")}</td>'
            f'<td><code>{_esc_disp(st.get("carrier") or "-")}</code></td>'
            f'<td>派生自: {_esc_disp(st.get("derived_from") or "-")}<br/>'
            f'失效条件: {_esc_disp(st.get("invalidated_by") or "-")}<br/>'
            f'重建方式: {_esc_disp(st.get("rebuilt_by") or "-")}</td>'
            f'</tr>'
        )
    parts.append(
        '<section class="osmp-appendix-section">'
        '<h3>3. 状态主权完整表</h3>'
        '<div class="table-scroll"><table class="osmp-appendix-table">'
        '<thead><tr><th>状态标识</th><th>类型</th><th>所属模块</th><th>载体</th><th>派生与重建契约</th></tr></thead>'
        f'<tbody>{"".join(st_rows) or "<tr><td colspan=5>未声明状态主权项。</td></tr>"}</tbody></table></div>'
        '</section>'
    )

    # 4. 核心逻辑分叉前后对照表与状态机异常后置三态矩阵
    core_logic = norm.get("core_logic") if isinstance(norm.get("core_logic"), dict) else {}
    seq_html_parts: list[str] = []
    for seq in core_logic.get("sequences") or []:
        if not isinstance(seq, dict):
            continue
        fork = seq.get("fork") if isinstance(seq.get("fork"), dict) else {}
        before_actions = "；".join(
            str(it.get("action") or "")
            for it in (fork.get("branch_before") or [])
            if isinstance(it, dict) and str(it.get("action") or "").strip()
        ) or "-"
        after_actions = "；".join(
            str(it.get("action") or "")
            for it in (fork.get("branch_after") or [])
            if isinstance(it, dict) and str(it.get("action") or "").strip()
        ) or "-"
        seq_anchor = f'appendix-logic-{_esc(plan_ir.safe_archify_id(str(seq.get("id") or "")))}'
        seq_html_parts.append(
            f'<div id="{seq_anchor}" class="osmp-appendix-block">'
            f'<h4>时序分叉 {_esc_disp(seq.get("id", ""))}：{_esc_disp(seq.get("title", ""))}</h4>'
            '<div class="table-scroll"><table class="osmp-appendix-table">'
            '<thead><tr><th>维度</th><th>Before（旧路径）</th><th>After（新路径）</th></tr></thead>'
            '<tbody>'
            f'<tr><td>分叉点 / 等价性</td><td>{_esc_disp(fork.get("divergence_point") or "-")}</td><td>{_esc_disp(fork.get("equivalence") or "behavioral_change")}</td></tr>'
            f'<tr><td>守卫条件</td><td>{_esc_disp(fork.get("guard_before") or "-")}</td><td>{_esc_disp(fork.get("guard_after") or "-")}</td></tr>'
            f'<tr><td>分支动作</td><td>{_esc_disp(before_actions)}</td><td>{_esc_disp(after_actions)}</td></tr>'
            '</tbody></table></div>'
            '</div>'
        )
    sm_html_parts: list[str] = []
    for sm in core_logic.get("state_machines") or []:
        if not isinstance(sm, dict):
            continue
        invs = [str(inv).strip() for inv in (sm.get("invariants") or []) if str(inv).strip()]
        inv_html = (
            f'<ul>{"".join(f"<li>不变量：{_esc_disp(inv)}</li>" for inv in invs)}</ul>'
            if invs
            else ""
        )
        tr_rows: list[str] = []
        for t_idx, tr in enumerate(sm.get("transitions") or []):
            if not isinstance(tr, dict):
                continue
            tid = str(tr.get("id") or f"T-{t_idx + 1}")
            top = str(tr.get("op") or "keep")
            t_cls, t_badge = _OP_BADGE_META.get(top, ("op-keep", top.upper()))
            fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
            tr_rows.append(
                f'<tr>'
                f'<td><span class="{t_cls}">{_esc(t_badge)}</span> <strong>{_esc_disp(tid)}</strong><br/>'
                f'{_esc_disp(tr.get("from_state", ""))} -&gt; {_esc_disp(tr.get("to_state", ""))}</td>'
                f'<td>事件: {_esc_disp(tr.get("event") or "-")}<br/>守卫: {_esc_disp(tr.get("guard") or "-")}<br/>动作: {_esc_disp(tr.get("action") or "-")}</td>'
                f'<td>'
                f'<div><span class="osmp-pill">DISK</span>{_esc_disp(fp.get("disk") or "-")}</div>'
                f'<div><span class="osmp-pill">MEM</span>{_esc_disp(fp.get("memory") or "-")}</div>'
                f'<div><span class="osmp-pill">RETRY</span>{_esc_disp(fp.get("retry") or "-")}</div>'
                f'</td>'
                f'</tr>'
            )
        sm_anchor = f'appendix-logic-{_esc(plan_ir.safe_archify_id(str(sm.get("id") or "")))}'
        sm_html_parts.append(
            f'<div id="{sm_anchor}" class="osmp-appendix-block">'
            f'<h4>状态机 {_esc_disp(sm.get("id", ""))}：{_esc_disp(sm.get("title", ""))}</h4>'
            f'{inv_html}'
            '<div class="table-scroll"><table class="osmp-appendix-table">'
            '<thead><tr><th>转移</th><th>事件 / 守卫 / 动作</th><th>异常恢复后置三态</th></tr></thead>'
            f'<tbody>{"".join(tr_rows) or "<tr><td colspan=3>未声明状态转移。</td></tr>"}</tbody></table></div>'
            '</div>'
        )
    parts.append(
        '<section class="osmp-appendix-section">'
        '<h3>4. 核心逻辑分叉对照与状态机异常后置三态矩阵</h3>'
        f'{"".join(seq_html_parts)}{"".join(sm_html_parts)}'
        '</section>'
    )

    # 5. 并发波次工单泳道
    wo_rows: list[str] = []
    for wo in orders:
        leaves_txt = ", ".join(str(x) for x in (wo.get("leaves") or [])) or "-"
        touches_txt = ", ".join(str(x) for x in (wo.get("touches") or [])) or "-"
        shared_txt = ", ".join(str(x) for x in (wo.get("shared_touches") or []))
        shared_cell = f"<br/>共享写面: <code>{_esc_disp(shared_txt)}</code>" if shared_txt else ""
        wo_rows.append(
            f'<tr>'
            f'<td><strong>{_esc_disp(wo.get("wo_id", ""))}</strong></td>'
            f'<td>Wave {_esc_disp(wo.get("wave", 1))}</td>'
            f'<td>{_esc_disp(wo.get("status", "pending"))} / w={_esc_disp(wo.get("weight", 1))} / {_esc_disp(wo.get("batch_reason", "atomic"))}</td>'
            f'<td><code>{_esc_disp(leaves_txt)}</code></td>'
            f'<td><code>{_esc_disp(touches_txt)}</code>{shared_cell}</td>'
            f'</tr>'
        )
    parts.append(
        '<section id="work-orders-dag" class="osmp-appendix-section">'
        f'<h3>5. 并发波次工单泳道（{len(orders)} 单）</h3>'
        f'{_render_wo_inline_svg(orders)}'
        '<div class="table-scroll"><table class="osmp-appendix-table">'
        '<thead><tr><th>工单</th><th>波次</th><th>状态 / 权重 / 原因</th><th>叶号</th><th>写面</th></tr></thead>'
        f'<tbody>{"".join(wo_rows) or "<tr><td colspan=5>当前计划无可执行工单。</td></tr>"}</tbody></table></div>'
        '</section>'
    )

    # 6. 全量真实 Git Diff 代码切片（100% 零截断）
    diff_blocks_html: list[str] = []
    if git_diff.get("available") and git_diff.get("files"):
        for finfo in git_diff["files"]:
            lines_out: list[str] = []
            for hunk in finfo.get("hunks") or []:
                lines_out.append(str(hunk.get("header") or ""))
                for ln in hunk.get("lines") or []:
                    prefix = {"add": "+", "del": "-", "ctx": " "}.get(ln.get("type"), "")
                    lines_out.append(f"{prefix}{ln.get('text', '')}")
            full_text = "\n".join(lines_out) or "(empty diff)"
            title_base = f"{finfo.get('status', 'modified')} {finfo.get('path', '')} (+{finfo.get('additions', 0)}/-{finfo.get('deletions', 0)})"
            diff_blocks_html.append(
                f'<div class="osmp-diff-file">'
                f'<div class="osmp-diff-header">{_esc_disp(title_base)}</div>'
                f'<pre class="osmp-diff-pre"><code>{_esc_disp(full_text)}</code></pre>'
                f'</div>'
            )
    else:
        diff_blocks_html.append("<p>当前工作树相对基线无代码差异，或不在 Git 仓库中。</p>")
    parts.append(
        '<section id="git-diff-reference" class="osmp-appendix-section">'
        f'<h3>6. 真实 Git Diff 备查（+{_esc_disp(git_diff.get("total_additions", 0))}/-{_esc_disp(git_diff.get("total_deletions", 0))}）</h3>'
        f'{"".join(diff_blocks_html)}'
        '</section>'
    )

    sec_no = 7
    core_suite = (
        proj.get("core_suite")
        if isinstance(proj.get("core_suite"), dict)
        else plan_ir.resolve_effective_core_suite(norm)
    )
    if isinstance(core_suite, dict):
        cs_op = str(core_suite.get("op") or "keep")
        cs_cls, cs_badge = _OP_BADGE_META.get(cs_op, ("op-keep", cs_op.upper()))
        runner_cmd = str(core_suite.get("runner_command") or "").strip()
        runner_html = f"<code>{_esc(runner_cmd)}</code>" if runner_cmd else "-"
        case_paths = [str(p) for p in (core_suite.get("case_paths") or []) if str(p).strip()]
        case_html = (
            "<ul>" + "".join(f"<li><code>{_esc(p)}</code></li>" for p in case_paths) + "</ul>"
            if case_paths
            else "-"
        )
        ci_manifests = [str(p) for p in (core_suite.get("ci_manifests") or []) if str(p).strip()]
        ci_html = (
            "<ul>" + "".join(f"<li><code>{_esc(p)}</code></li>" for p in ci_manifests) + "</ul>"
            if ci_manifests
            else "-"
        )
        ci_tokens = [str(t) for t in (core_suite.get("ci_match_tokens") or []) if str(t).strip()]
        tokens_html = (
            ", ".join(f"<code>{_esc(t)}</code>" for t in ci_tokens)
            if ci_tokens
            else "-"
        )
        rate = core_suite.get("min_mutation_kill_rate")
        if isinstance(rate, (int, float)) and not isinstance(rate, bool):
            rate_html = _esc(f"{int(round(rate * 100))}%（{rate}）")
        elif rate is not None:
            rate_html = _esc(str(rate))
        else:
            rate_html = "-"
        cs_leaves = [str(lf) for lf in (core_suite.get("leaves") or []) if str(lf).strip()]
        leaves_html = (
            ", ".join(f"<code>{_esc(lf)}</code>" for lf in cs_leaves)
            if cs_leaves
            else "-"
        )
        waive_reason = str(core_suite.get("waive_orphan_golden_reason") or "").strip()
        waive_row = (
            f"<tr><th>孤儿金标豁免理由</th><td>{_esc(waive_reason)}</td></tr>"
            if waive_reason
            else ""
        )
        parts.append(
            '<section id="appendix-core-suite" class="osmp-appendix-section">'
            f'<h3>{sec_no}. 常驻核心端到端守护与 CI 契约明细</h3>'
            '<div class="table-scroll"><table class="osmp-appendix-table">'
            '<tbody>'
            f'<tr><th>操作类型</th><td><span class="{cs_cls}">{_esc(cs_badge)}</span></td></tr>'
            f'<tr><th>核心套件执行命令</th><td>{runner_html}</td></tr>'
            f'<tr><th>受控核心路径</th><td>{case_html}</td></tr>'
            f'<tr><th>CI 清单文件</th><td>{ci_html}</td></tr>'
            f'<tr><th>CI 匹配标记</th><td>{tokens_html}</td></tr>'
            f'<tr><th>最低变异击杀门限</th><td>{rate_html}</td></tr>'
            f'<tr><th>承载叶</th><td>{leaves_html}</td></tr>'
            f'{waive_row}'
            '</tbody></table></div>'
            '</section>'
        )
        sec_no += 1

    sb_obj = stage_b if isinstance(stage_b, dict) else {}
    human_ces, engineering_ces = _split_stage_b_ces(sb_obj) if sb_obj.get("present") else ([], [])
    if engineering_ces:
        eng_rows: list[str] = []
        for ce in engineering_ces:
            cid = str(ce.get("id") or "-")
            kind = str(ce.get("kind") or "-")
            esc_val = str(ce.get("escalation") or "engineering")
            loc = str(ce.get("location") or ce.get("file") or "-")
            title = str(ce.get("title") or "-")
            repro = str(ce.get("repro_input") or "-")
            base_out = str(ce.get("baseline_output") or "-")
            cand_out = str(ce.get("candidate_output") or "-")
            eng_rows.append(
                f'<tr>'
                f'<td><code>{_esc_disp(cid)}</code></td>'
                f'<td><code>{_esc_disp(kind)}</code><br/><span class="osmp-pill">{_esc_disp(esc_val)}</span></td>'
                f'<td><code>{_esc_disp(loc)}</code></td>'
                f'<td>{_esc_disp(title)}<br/>输入: <code>{_esc_disp(repro)}</code><br/>基线/候选: <code>{_esc_disp(base_out)}</code> / <code>{_esc_disp(cand_out)}</code></td>'
                f'<td>已程序化闭环</td>'
                f'</tr>'
            )
        parts.append(
            f'<section id="engineering-audit-ledger" class="osmp-appendix-section">'
            f'<h3>{sec_no}. 工程自检与覆盖审计账（已程序化闭环 {len(engineering_ces)} 项，无需人工拍板）</h3>'
            '<div class="table-scroll"><table class="osmp-appendix-table">'
            '<thead><tr><th>标识</th><th>类型 / 分流</th><th>位置</th><th>摘要与输入输出</th><th>状态</th></tr></thead>'
            f'<tbody>{"".join(eng_rows)}</tbody></table></div>'
            '</section>'
        )
        sec_no += 1

    if human_ces:
        raw_blocks: list[str] = []
        for ce in human_ces:
            cid = str(ce.get("id") or "-")
            kind = str(ce.get("kind") or "-")
            loc = str(ce.get("location") or ce.get("file") or "-")
            sym = str(ce.get("symbol") or "-")
            title = str(ce.get("title") or "-")
            repro = str(ce.get("repro_input") or "-")
            base_out = str(ce.get("baseline_output") or "-")
            cand_out = str(ce.get("candidate_output") or "-")
            patch_txt = str(ce.get("mutant_patch") or "")
            patch_html = (
                f'<div class="osmp-diff-file"><div class="osmp-diff-header">{_esc_disp(cid)} 定位补丁 Diff</div>'
                f'<pre class="osmp-diff-pre"><code>{_esc_disp(patch_txt)}</code></pre></div>'
                if patch_txt
                else ""
            )
            ruling_html = (
                f'<p>已登记裁决：<code>{_esc_disp(json.dumps(ce["existing_ruling"], ensure_ascii=False))}</code></p>'
                if ce.get("existing_ruling")
                else ""
            )
            raw_obj = ce.get("raw")
            raw_json_html = (
                f'<pre class="osmp-diff-pre"><code>{_esc_disp(json.dumps(raw_obj, ensure_ascii=False, indent=2))}</code></pre>'
                if isinstance(raw_obj, dict)
                else ""
            )
            raw_blocks.append(
                f'<div id="appendix-ce-{_esc(plan_ir.safe_archify_id(cid))}" class="osmp-appendix-block">'
                f'<h4>{_esc_disp(cid)}（{_esc_disp(kind)}）@ <code>{_esc_disp(loc)}</code></h4>'
                '<div class="table-scroll"><table class="osmp-appendix-table">'
                '<tbody>'
                f'<tr><th>原始摘要</th><td>{_esc_disp(title)}</td><th>符号</th><td><code>{_esc_disp(sym)}</code></td></tr>'
                f'<tr><th>复现输入</th><td><code>{_esc_disp(repro)}</code></td><th>基线输出</th><td><code>{_esc_disp(base_out)}</code></td></tr>'
                f'<tr><th>候选输出</th><td colspan="3"><code>{_esc_disp(cand_out)}</code></td></tr>'
                '</tbody></table></div>'
                f'{ruling_html}{patch_html}{raw_json_html}'
                '</div>'
            )
        parts.append(
            f'<section id="stage-b-raw-evidence" class="osmp-appendix-section">'
            f'<h3>{sec_no}. Stage-B 待裁决项原始技术凭据与补丁（{len(human_ces)} 项）</h3>'
            f'{"".join(raw_blocks)}'
            '</section>'
        )

    return (
        '<details id="osmp-contract-appendix" class="osmp-contract-appendix">'
        '<summary>底层实现契约、波次工单与代码变更附录（默认折叠，支持展开或搜索检视）</summary>'
        f'{"".join(parts)}'
        '</details>'
    )


def _find_matching_section_end(doc: str, section_start: int) -> int:
    pos = section_start
    depth = 0
    tag_re = re.compile(r"<(/?)section\b[^>]*>", re.IGNORECASE)
    for m in tag_re.finditer(doc, pos):
        if m.group(1) == "/":
            depth -= 1
            if depth == 0:
                return m.start()
        else:
            depth += 1
    return -1


def _append_html_class(open_tag: str, cls_name: str) -> str:
    cls_m = re.search(r'\bclass="([^"]*)"', open_tag)
    if cls_m:
        existing = cls_m.group(1)
        if cls_name in existing.split():
            return open_tag
        return open_tag[: cls_m.start(1)] + f"{existing} {cls_name}" + open_tag[cls_m.end(1) :]
    return open_tag[:-1] + f' class="{cls_name}">'


def _enhance_tradeoffs_table_html(
    sec_html: str,
    ordered_adr_rows: list[dict],
    expected_unit_ids: set[str],
) -> str:
    """对 Archify 原生 comparison 表格做极薄增强：追加拍板确认列并绑定 data-unit-id。"""
    tbl_m = re.search(r"<table\b[^>]*>", sec_html, re.IGNORECASE)
    if not tbl_m:
        return sec_html
    tbl_end = sec_html.find("</table>", tbl_m.end())
    if tbl_end < 0:
        return sec_html

    tbl_open = _append_html_class(tbl_m.group(0), "osmp-tradeoffs-table")
    inner = sec_html[tbl_m.end():tbl_end]

    thead_m = re.search(r"(<thead\b[^>]*>[\s\S]*?)(</tr>)", inner, re.IGNORECASE)
    if thead_m:
        inner = inner[: thead_m.end(1)] + '<th scope="col">拍板确认</th>' + inner[thead_m.start(2):]

    tbody_m = re.search(r"(<tbody\b[^>]*>)([\s\S]*?)(</tbody>)", inner, re.IGNORECASE)
    if tbody_m:
        tbody_content = tbody_m.group(2)
        bound_uids: set[str] = set()
        row_idx = 0

        def _patch_row(rm: re.Match) -> str:
            nonlocal row_idx
            open_tr, body_tr, close_tr = rm.group(1), rm.group(2), rm.group(3)
            new_tr = _append_html_class(open_tr, "osmp-tradeoff-row")
            row = ordered_adr_rows[row_idx] if row_idx < len(ordered_adr_rows) else None
            row_idx += 1
            if isinstance(row, dict):
                uid = str(row.get("unit_id") or "")
                is_review_unit = bool(uid and uid in expected_unit_ids and uid not in bound_uids)
                if is_review_unit:
                    bound_uids.add(uid)
                    euid = _esc(uid)
                    if "data-unit-id=" not in new_tr:
                        new_tr = new_tr[:-1] + f' data-unit-id="{euid}">'
                    action_cell = (
                        f'<div class="osmp-unit-dock">'
                        f'<label class="osmp-unit-toggle"><input type="checkbox" data-unit-id="{euid}"><span>已确认</span></label>'
                        f'<button type="button" class="osmp-note-btn" data-note-unit="{euid}">[C 批注]</button>'
                        f'</div>'
                        f'<div class="osmp-unit-notes" data-notes-for="{euid}"></div>'
                    )
                else:
                    action_cell = "<span>参考项</span>"
                if row.get("high_risk"):
                    body_tr = re.sub(
                        r"(<th\b[^>]*>)",
                        r'\1<span class="op-remove">高风险</span> ',
                        body_tr,
                        count=1,
                        flags=re.IGNORECASE,
                    )
            else:
                action_cell = "<span>参考项</span>"
            return f"{new_tr}{body_tr}<td>{action_cell}</td>{close_tr}"

        new_tbody = re.sub(r"(<tr\b[^>]*>)([\s\S]*?)(</tr>)", _patch_row, tbody_content, flags=re.IGNORECASE)
        inner = inner[: tbody_m.start(2)] + new_tbody + inner[tbody_m.end(2):]

    return sec_html[: tbl_m.start()] + tbl_open + inner + sec_html[tbl_end:]


def _enhance_stage_b_table_html(
    sec_html: str,
    stage_b_ces: list[dict],
) -> str:
    """对 Stage-B 原生 comparison 表格追加第 4 列纯中文一键拍板决定并绑定 data-ce-row。"""
    tbl_m = re.search(r"<table\b[^>]*>", sec_html, re.IGNORECASE)
    if not tbl_m:
        return sec_html
    tbl_end = sec_html.find("</table>", tbl_m.end())
    if tbl_end < 0:
        return sec_html

    tbl_open = _append_html_class(tbl_m.group(0), "osmp-stage-b-table")
    inner = sec_html[tbl_m.end():tbl_end]

    thead_m = re.search(r"(<thead\b[^>]*>[\s\S]*?)(</tr>)", inner, re.IGNORECASE)
    if thead_m:
        inner = inner[: thead_m.end(1)] + '<th scope="col">您的拍板决定</th>' + inner[thead_m.start(2):]

    tbody_m = re.search(r"(<tbody\b[^>]*>)([\s\S]*?)(</tbody>)", inner, re.IGNORECASE)
    if tbody_m:
        tbody_content = tbody_m.group(2)
        row_idx = 0

        def _patch_row(rm: re.Match) -> str:
            nonlocal row_idx
            open_tr, body_tr, close_tr = rm.group(1), rm.group(2), rm.group(3)
            new_tr = _append_html_class(open_tr, "osmp-stage-b-row")
            ce = stage_b_ces[row_idx] if row_idx < len(stage_b_ces) else None
            row_idx += 1
            if isinstance(ce, dict):
                cid = str(ce.get("id") or "")
                ecid = _esc(cid)
                if "data-ce-row=" not in new_tr:
                    new_tr = new_tr[:-1] + f' data-ce-row="{ecid}">'
                action_cell = _render_stage_b_controls_html(ce)
            else:
                action_cell = "<span>-</span>"
            return f"{new_tr}{body_tr}<td>{action_cell}</td>{close_tr}"

        new_tbody = re.sub(r"(<tr\b[^>]*>)([\s\S]*?)(</tr>)", _patch_row, tbody_content, flags=re.IGNORECASE)
        inner = inner[: tbody_m.start(2)] + new_tbody + inner[tbody_m.end(2):]

    return sec_html[: tbl_m.start()] + tbl_open + inner + sec_html[tbl_end:]


def _inject_panel_enhancements(
    raw_html: str,
    panel_to_unit: dict[str, str],
    stage_b_ces: list[dict],
    act_tags: dict[str, str] | None = None,
    ordered_adr_rows: list[dict] | None = None,
    expected_unit_ids: set[str] | None = None,
) -> str:
    """在 Archify 渲染的 <section id="..."> 上注入四幕标记、单元确认控件、第四幕拍板列与 Stage-B 一键拍板列。"""
    edits: list[tuple[int, int, str]] = []
    act_map = act_tags or {}

    ans_m = _ANSWER_SECTION_RE.search(raw_html)
    if ans_m and "data-osmp-act=" not in ans_m.group(1):
        edits.append((ans_m.start(1), ans_m.end(1), ans_m.group(1)[:-1] + ' data-osmp-act="act-1-background">'))

    tradeoffs_pid = ""
    stage_b_table_pid = ""
    for m in _PANEL_SECTION_RE.finditer(raw_html):
        open_tag = m.group(1)
        pid = m.group(2)
        uid = panel_to_unit.get(pid)
        act_name = act_map.get(pid)
        is_tradeoffs = act_name == "act-4-tradeoffs" or pid == _TRADEOFFS_PANEL_ID
        is_stage_b_table = pid == _STAGE_B_TABLE_PANEL_ID and bool(stage_b_ces)
        if is_tradeoffs:
            tradeoffs_pid = pid
        if is_stage_b_table:
            stage_b_table_pid = pid
        if not uid and not act_name and not is_tradeoffs and not is_stage_b_table:
            continue

        sec_end = _find_matching_section_end(raw_html, m.start())
        if sec_end < 0:
            continue

        new_open_tag = open_tag
        extra_attrs = ""
        if act_name and "data-osmp-act=" not in new_open_tag:
            extra_attrs += f' data-osmp-act="{_esc(act_name)}"'
        if uid and "data-unit-id=" not in new_open_tag:
            extra_attrs += f' data-unit-id="{_esc(uid)}"'
        if extra_attrs:
            new_open_tag = new_open_tag[:-1] + extra_attrs + ">"
        if new_open_tag != open_tag:
            edits.append((m.start(), m.end(), new_open_tag))

        header_close = raw_html.find("</header>", m.end(), sec_end)
        if uid:
            dock_ctrl = (
                f'<div class="osmp-unit-dock">'
                f'<label class="osmp-unit-toggle">'
                f'<input type="checkbox" data-unit-id="{_esc(uid)}">'
                f'<span>已确认</span></label>'
                f'<button type="button" class="osmp-note-btn" data-note-unit="{_esc(uid)}">[C 批注]</button>'
                f'</div>'
            )
            if header_close >= 0:
                edits.append((header_close, header_close, dock_ctrl))
            else:
                edits.append((m.end(), m.end(), dock_ctrl))

            notes_slot = f'<div class="osmp-unit-notes" data-notes-for="{_esc(uid)}"></div>'
            edits.append((sec_end, sec_end, notes_slot))

    edits.sort(key=lambda item: (item[0], item[1]), reverse=True)
    out = raw_html
    for start, end, repl in edits:
        out = out[:start] + repl + out[end:]

    if stage_b_table_pid and stage_b_ces:
        sb_m = re.search(rf'<section\b[^>]*\bid="{re.escape(stage_b_table_pid)}"[^>]*>', out)
        if sb_m:
            sb_end = _find_matching_section_end(out, sb_m.start())
            if sb_end >= 0:
                close_gt = out.find(">", sb_end)
                if close_gt >= 0:
                    patched_sb = _enhance_stage_b_table_html(
                        out[sb_m.start():close_gt + 1],
                        stage_b_ces,
                    )
                    out = out[: sb_m.start()] + patched_sb + out[close_gt + 1 :]

    if tradeoffs_pid:
        tr_m = re.search(rf'<section\b[^>]*\bid="{re.escape(tradeoffs_pid)}"[^>]*>', out)
        if tr_m:
            tr_end = _find_matching_section_end(out, tr_m.start())
            if tr_end >= 0:
                close_gt = out.find(">", tr_end)
                if close_gt >= 0:
                    patched = _enhance_tradeoffs_table_html(
                        out[tr_m.start():close_gt + 1],
                        list(ordered_adr_rows or []),
                        set(expected_unit_ids or set()),
                    )
                    out = out[: tr_m.start()] + patched + out[close_gt + 1 :]

    return out


def _short_jump_label(unit: dict, counts_by_kind: dict[str, int]) -> str:
    kind = str(unit.get("kind") or "")
    uid = str(unit.get("unit_id") or "")
    tail = uid.split(":")[-1]
    if kind == "adr":
        return tail[:16]
    if kind == "architecture":
        return "架构与主权"
    if kind == "sequence":
        return "时序分叉" if counts_by_kind.get("sequence", 0) <= 1 else f"时序:{tail[:10]}"
    if kind == "state_machine":
        return "状态机" if counts_by_kind.get("state_machine", 0) <= 1 else f"状态机:{tail[:10]}"
    if kind in ("expected_breaks", "breaks"):
        return "预期破坏"
    raw_t = _sanitize_display_text(unit.get("title") or tail).strip()
    return raw_t[:12] or tail[:12]


def _inject_decision_dock(
    raw_explainer_html: str,
    delta_html: str,
    plan: dict,
    lock_info: dict,
    cli_cmds: dict,
    truth_envelope: dict,
    units: list[dict],
    panel_to_unit: dict[str, str],
    stage_b_ces: list[dict],
    stage_b: dict,
    active_fb: dict | None,
    proj: dict | None = None,
    orders: list | None = None,
    git_diff: dict | None = None,
    act_tags: dict[str, str] | None = None,
    ordered_adr_rows: list[dict] | None = None,
) -> tuple[str, set[str]]:
    norm = plan_ir.normalize_plan(plan)
    proj_obj = proj if isinstance(proj, dict) else plan_ir.build_canonical_review_projection(norm)
    brief = proj_obj.get("executive_brief")
    if not isinstance(brief, dict):
        brief = plan_ir.build_executive_brief_projection(norm)
    orders_list = list(orders or [])
    diff_obj = git_diff if isinstance(git_diff, dict) else {}

    units_by_id = {u["unit_id"]: u for u in units}
    expected_unit_ids = set(units_by_id.keys())
    adr_rows = list(ordered_adr_rows) if ordered_adr_rows is not None else sorted(
        [t for t in _build_tradeoffs_rows(norm, brief, units) if isinstance(t, dict)],
        key=lambda item: (0 if item.get("high_risk") else 1),
    )

    enhanced = _inject_panel_enhancements(
        raw_explainer_html,
        panel_to_unit,
        stage_b_ces,
        act_tags=act_tags,
        ordered_adr_rows=adr_rows,
        expected_unit_ids=expected_unit_ids,
    )

    appendix_html = _render_contract_appendix_html(
        norm=norm,
        proj=proj_obj,
        units=units,
        orders=orders_list,
        git_diff=diff_obj,
        stage_b=stage_b,
    )

    # 先对主视口 HTML（剔除隐藏块）扫描真实自上而下 DOM 单元顺序，保证 dock_order == chip_order == dom_order。
    primary_no_hidden = _HIDDEN_BLOCK_RE.sub(" ", enhanced)
    seen_order: list[str] = []
    for uid in _UNIT_CONTAINER_RE.findall(primary_no_hidden):
        if uid in units_by_id and uid not in seen_order:
            seen_order.append(uid)
    ordered_units = [units_by_id[uid] for uid in seen_order]
    for u in units:
        if u["unit_id"] not in seen_order:
            ordered_units.append(u)

    found_unit_ids = set(_UNIT_CONTAINER_RE.findall(primary_no_hidden)) & set(_UNIT_CHECKBOX_RE.findall(primary_no_hidden))

    human_ces, engineering_ces = _split_stage_b_ces(stage_b)
    status_label = "STAGE-B" if _is_stage_b_active(stage_b) else lock_info["status"]
    ce_sha = str(truth_envelope.get("counterexamples_sha256") or "NONE")
    storage_ns = f"osmp:v3:{plan.get('change', '')}:{lock_info['current_sha256']}:{ce_sha}"

    counts_by_kind: dict[str, int] = {}
    for u in ordered_units:
        k = str(u.get("kind") or "")
        counts_by_kind[k] = counts_by_kind.get(k, 0) + 1

    jump_chips = "".join(
        f'<button type="button" class="osmp-jump-chip" data-jump-unit="{_esc(u["unit_id"])}" '
        f'title="{_esc_disp(u.get("title", u["unit_id"]))}">{_esc(_short_jump_label(u, counts_by_kind))}</button>'
        for u in ordered_units
    )

    masked_sign_cmd = cli_cmds["sign_cmd"].split("--ack ")[0] + "--ack '<勾选全部审阅焦点后解锁>'"
    sign_cmd_prefix = cli_cmds["sign_cmd"].split("--ack ")[0] + "--ack "
    is_ssr_signed = status_label == "SIGNED"
    if human_ces:
        ssr_progress = f"0/{len(human_ces)} 已裁决"
        ssr_cta_label = f"待裁决反例 ({len(human_ces)})"
    elif is_ssr_signed:
        ssr_progress = f"已签字锁定 ({len(ordered_units)}/{len(ordered_units)})"
        ssr_cta_label = "已签字锁定"
    else:
        ssr_progress = f"0/{len(ordered_units)} 已确认"
        ssr_cta_label = f"待确认 {len(ordered_units)} 项"
    ssr_cta_cls = "osmp-primary-cta is-signed" if is_ssr_signed else "osmp-primary-cta"
    leaf_amend_notice = (
        '<div id="osmp-leaf-amend-notice" class="osmp-leaf-amend-notice" role="status">'
        '高层架构未变，属叶级修订，可执行 <code>osmp amend-leaves</code> 免重签刷新锁，或在此重新签核'
        '</div>'
        if lock_info.get("leaf_amendment_eligible")
        else ""
    )
    top_bar = (
        f'<div id="osmp-decision-bar" role="region" aria-label="OSMP Decision Dock">'
        f'<span id="osmp-status-pill" class="osmp-status-pill osmp-status-{_esc(status_label)}">{_esc(status_label)}</span>'
        f'<span id="osmp-progress">{_esc(ssr_progress)}</span>'
        f'<div class="osmp-jump-list">{jump_chips}</div>'
        f'<button type="button" id="osmp-open-delta" class="osmp-bar-btn">全量拓扑 Delta</button>'
        f'<button type="button" id="osmp-toggle-offline" class="osmp-bar-btn">离线命令</button>'
        f'<button type="button" id="osmp-primary-cta" class="{ssr_cta_cls}" disabled>{_esc(ssr_cta_label)}</button>'
        f'</div>'
        f'{leaf_amend_notice}'
        f'<div id="osmp-stale-banner" hidden></div>'
        f'<div id="osmp-cmd-receipt" hidden>命令回执：<code></code></div>'
    )
    offline_tools = (
        f'<details id="osmp-offline-tools" class="osmp-legend-bar">'
        f'<summary>图例、快捷键与离线 CLI 签字命令（J/K 切换 · Space 确认 · C 批注 · Cmd+Enter 提交 · Esc 关闭）</summary>'
        f'<div class="osmp-legend-inner" hidden>'
        f'<span>架构变更图例：</span>'
        f'<span class="op-add">+ ADD</span>'
        f'<span class="op-modify">~ MOD</span>'
        f'<span class="op-remove">- DEL</span>'
        f'<span class="op-keep">KEEP</span>'
        f'<button type="button" id="osmp-copy-cmd" class="osmp-bar-btn" disabled tabindex="-1" aria-hidden="true">复制签字命令</button>'
        f'<code id="osmp-sign-cmd-preview">{_esc(masked_sign_cmd)}</code>'
        f'</div>'
        f'</details>'
    )

    dock_data = {
        "change": plan.get("change", ""),
        "status": lock_info["status"],
        "plan_sha256": lock_info["current_sha256"],
        "ack_digest": lock_info["current_ack_digest"],
        "architectural_sha256": lock_info.get("architectural_sha256", ""),
        "locked_architectural_sha256": lock_info.get("locked_architectural_sha256", ""),
        "architecture_unchanged": bool(lock_info.get("architecture_unchanged", False)),
        "leaf_amendment_eligible": bool(lock_info.get("leaf_amendment_eligible", False)),
        "storage_namespace": storage_ns,
        "validate_sh": cli_cmds["validate_sh"],
        "change_dir": cli_cmds["change_dir"],
        "review_cmd": cli_cmds["review_cmd"],
        "sign_cmd": cli_cmds["sign_cmd"],
        "sign_cmd_prefix": sign_cmd_prefix,
        "step_cmd": cli_cmds["step_cmd"],
        "rule_cmd_prefix": cli_cmds["rule_cmd_prefix"],
        "feedback_cmd_prefix": cli_cmds["feedback_cmd_prefix"],
        "units": [
            {"unit_id": u["unit_id"], "kind": u["kind"], "title": _sanitize_display_text(u.get("title", ""))}
            for u in ordered_units
        ],
        "stage_b": {
            "present": bool(stage_b.get("present")),
            "active": _is_stage_b_active(stage_b),
            "hard_blocks_count": len(stage_b.get("hard_blocks") or []),
            "engineering_count": len(engineering_ces),
            "counterexamples": [
                {
                    "id": ce["id"],
                    "kind": ce["kind"],
                    "default_reason": _stage_b_prefill_defaults(ce)[0],
                    "default_law_kind": _stage_b_prefill_defaults(ce)[1],
                    "default_law_target": _stage_b_prefill_defaults(ce)[2],
                }
                for ce in human_ces
            ],
        },
        "active_feedback": active_fb if isinstance(active_fb, dict) else None,
        "endpoints": {
            "status": "/api/status",
            "sign": "/api/sign",
            "feedback": "/api/feedback",
            "rule": "/api/rule",
        },
    }

    delta_dialog = (
        f'<dialog id="osmp-delta-dialog" aria-label="Architecture Delta">'
        f'<header><span>全量拓扑 Architecture Delta（Before / Delta / After）</span>'
        f'<button type="button" id="osmp-close-delta" class="osmp-bar-btn">关闭</button></header>'
        f'<iframe id="osmp-delta-frame" title="Architecture Delta"></iframe>'
        f'<script type="application/octet-stream" id="osmp-delta-gz">'
        f'{base64.b64encode(gzip.compress(delta_html.encode("utf-8"), 9, mtime=0)).decode("ascii")}</script>'
        f'</dialog>'
    )
    note_dialog = (
        f'<dialog id="osmp-note-dialog" aria-label="原位批注">'
        f'<h3 style="margin:0 0 6px;">添加原位批注</h3>'
        f'<div id="osmp-note-unit-label" style="font-size:12px;"></div>'
        f'<input id="osmp-note-quote" type="text" placeholder="引用文本或节点（可选）">'
        f'<textarea id="osmp-note-body" rows="4" placeholder="输入具体修改意见，提交后落盘 .osmp/feedback.json 驱动返工"></textarea>'
        f'<div style="display:flex;gap:8px;justify-content:flex-end;">'
        f'<button type="button" id="osmp-note-cancel" class="osmp-bar-btn">取消</button>'
        f'<button type="button" id="osmp-note-save" class="osmp-primary-cta">保存批注</button>'
        f'</div></dialog>'
    )

    data_scripts = (
        f'<script type="application/json" id="osmp-truth-envelope">{_safe_json_for_script(truth_envelope)}</script>\n'
        f'<script type="application/json" id="osmp-dock-data">{_safe_json_for_script(dock_data)}</script>\n'
        f'{delta_dialog}\n{note_dialog}\n{_DOCK_JS}'
    )

    if "</head>" in enhanced:
        enhanced = enhanced.replace("</head>", f"{_DOCK_CSS}\n</head>", 1)
    elif "</HEAD>" in enhanced:
        enhanced = enhanced.replace("</HEAD>", f"{_DOCK_CSS}\n</HEAD>", 1)
    else:
        enhanced = _DOCK_CSS + "\n" + enhanced

    body_match = re.search(r"<body\b[^>]*>", enhanced, re.IGNORECASE)
    if body_match:
        ins = body_match.end()
        enhanced = enhanced[:ins] + "\n" + top_bar + "\n" + enhanced[ins:]
    else:
        enhanced = top_bar + "\n" + enhanced

    if "</main>" in enhanced:
        enhanced = enhanced.replace("</main>", f"{appendix_html}\n</main>\n{offline_tools}", 1)
    else:
        data_scripts = f"{appendix_html}\n{offline_tools}\n{data_scripts}"

    if "</body>" in enhanced:
        enhanced = enhanced.replace("</body>", f"\n{data_scripts}\n</body>", 1)
    elif "</BODY>" in enhanced:
        enhanced = enhanced.replace("</BODY>", f"\n{data_scripts}\n</BODY>", 1)
    else:
        enhanced = enhanced + "\n" + data_scripts

    return enhanced, found_unit_ids


# ---------------------------------------------------------------------------
# 公开主入口：原子渲染与防漂移校验
# ---------------------------------------------------------------------------

def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp_path.write_text(text, encoding="utf-8")
    os.replace(tmp_path, path)


def render_html(change_dir, output_path=None) -> tuple:
    """经 Archify CLI 原子编译 LOGICAL_PLAN.html、ARCHITECTURE_DELTA.html 与 view-manifest.json。"""
    lines: list[str] = []
    cdir = Path(change_dir).resolve()
    try:
        plan = plan_ir.load_plan(str(cdir))
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        fail(lines, f"view:计划缺失 {exc}", "view:计划缺失")
        return 1, lines, ""

    cli_cmd, cli_err = resolve_archify_cli()
    if not cli_cmd:
        rc = fail(
            lines,
            f"view:archify依赖缺失 {cli_err}（请安装 tt-a1i/archify v3.4+ 或设置 OSMP_ARCHIFY_BIN）",
            "view:archify依赖缺失",
        )
        return rc, lines, ""

    if os.environ.get("OSMP_ARCHIFY_FORCE_FAIL", "").strip() == "1":
        rc = fail(lines, "view:archify编译失败 OSMP_ARCHIFY_FORCE_FAIL=1", "view:archify编译失败")
        return rc, lines, ""

    proven = proven_leaves_of(cdir)
    orders = compute_work_orders(plan, proven_set=proven)
    lock_info = lock_status_of(cdir, plan=plan)
    probe_raw = _load_json_if_exists(cdir / ".osmp" / "probe.json")
    ce_raw = _load_json_if_exists(cdir / ".osmp" / "counterexamples.json")
    stage_b = _load_stage_b(cdir, plan)
    active_fb = _load_active_feedback(cdir, lock_info["current_sha256"])
    git_diff = _collect_git_diff(cdir, lock_info, probe_raw, plan, orders)

    truth_envelope = plan_ir.compute_truth_envelope(str(cdir), plan=plan)
    proj = plan_ir.build_canonical_review_projection(
        plan,
        probe=probe_raw if isinstance(probe_raw, dict) else None,
        git_diff=git_diff,
        counterexamples=ce_raw if isinstance(ce_raw, dict) else None,
    )
    repo_root = plan_ir._resolve_repo_root(None, cdir)
    eff_cs = plan_ir.resolve_effective_core_suite(plan, repo_root=repo_root)
    if eff_cs is not None:
        proj["core_suite"] = eff_cs
    cli_cmds = build_cli_commands(str(cdir), lock_info["current_sha256"], lock_info["current_ack_digest"])
    units = plan_ir.derive_review_units(plan)
    expected_unit_ids = {u["unit_id"] for u in units}

    explainer_doc, panel_to_unit, stage_b_ces, act_tags, ordered_adr_rows = _build_explainer_doc(
        plan=plan,
        proj=proj,
        lock_info=lock_info,
        orders=orders,
        git_diff=git_diff,
        stage_b=stage_b,
        truth_envelope=truth_envelope,
        active_fb=active_fb,
    )
    base_spec = _sanitize_arch_spec_details(proj["base_architecture_spec"], "base.architecture.html")
    head_spec = _sanitize_arch_spec_details(proj["head_architecture_spec"], "head.architecture.html")
    merged_spec = _sanitize_arch_spec_details(proj["merged_architecture_spec"], "merged.architecture.html")

    archify_dir = cdir / ".osmp" / "archify"
    archify_dir.mkdir(parents=True, exist_ok=True)
    version_salt = _archify_version_salt(cli_cmd)

    with tempfile.TemporaryDirectory(prefix="osmp-archify-stage-", dir=str(archify_dir)) as stage_tmp:
        stage = Path(stage_tmp)
        explainer_json_path = stage / "review.explainer.json"
        base_json_path = stage / "base.architecture.json"
        head_json_path = stage / "head.architecture.json"
        merged_json_path = stage / "merged.architecture.json"
        raw_explainer_html_path = stage / "raw.explainer.html"
        raw_delta_html_path = stage / "raw.delta.html"

        explainer_text = json.dumps(explainer_doc, ensure_ascii=False, indent=2)
        base_text = json.dumps(base_spec, ensure_ascii=False, indent=2)
        head_text = json.dumps(head_spec, ensure_ascii=False, indent=2)
        merged_text = json.dumps(merged_spec, ensure_ascii=False, indent=2)

        explainer_json_path.write_text(explainer_text, encoding="utf-8")
        base_json_path.write_text(base_text, encoding="utf-8")
        head_json_path.write_text(head_text, encoding="utf-8")
        merged_json_path.write_text(merged_text, encoding="utf-8")

        exp_ok, exp_err = _run_archify_cached(
            cli_cmd=cli_cmd,
            version_salt=version_salt,
            kind="explainer",
            canonical_key_text=explainer_text,
            sub_args=[
                "finalize",
                "explainer",
                str(explainer_json_path),
                str(raw_explainer_html_path),
                "--no-update-notice",
                "--writing",
                "off",
                "--json",
            ],
            out_file=raw_explainer_html_path,
        )
        if not exp_ok:
            rc = fail(lines, f"view:archify编译失败 explainer: {exp_err}", "view:archify编译失败")
            return rc, lines, ""

        delta_ok, delta_err = _run_archify_cached(
            cli_cmd=cli_cmd,
            version_salt=version_salt,
            kind="arch-delta",
            canonical_key_text=f"{base_text}\n---\n{head_text}",
            sub_args=[
                "compare",
                "architecture",
                str(base_json_path),
                str(head_json_path),
                str(raw_delta_html_path),
                "--json",
            ],
            out_file=raw_delta_html_path,
        )
        if not delta_ok and "no-shared-component-id" in delta_err:
            delta_ok, delta_err = _run_archify_cached(
                cli_cmd=cli_cmd,
                version_salt=version_salt,
                kind="arch-merged-fallback",
                canonical_key_text=merged_text,
                sub_args=[
                    "finalize",
                    "architecture",
                    str(merged_json_path),
                    str(raw_delta_html_path),
                    "--no-update-notice",
                    "--json",
                ],
                out_file=raw_delta_html_path,
            )
        if not delta_ok:
            rc = fail(lines, f"view:archify编译失败 architecture_delta: {delta_err}", "view:archify编译失败")
            return rc, lines, ""

        raw_explainer_html = raw_explainer_html_path.read_text(encoding="utf-8")
        raw_delta_html = raw_delta_html_path.read_text(encoding="utf-8")

        final_html, found_unit_ids = _inject_decision_dock(
            raw_explainer_html=raw_explainer_html,
            delta_html=raw_delta_html,
            plan=plan,
            lock_info=lock_info,
            cli_cmds=cli_cmds,
            truth_envelope=truth_envelope,
            units=units,
            panel_to_unit=panel_to_unit,
            stage_b_ces=stage_b_ces,
            stage_b=stage_b,
            active_fb=active_fb,
            proj=proj,
            orders=orders,
            git_diff=git_diff,
            act_tags=act_tags,
            ordered_adr_rows=ordered_adr_rows,
        )

        if found_unit_ids != expected_unit_ids:
            rc = fail(
                lines,
                f"view:archify编译失败 审阅单元双射校验失败 expected={sorted(expected_unit_ids)} actual={sorted(found_unit_ids)}",
                "view:archify编译失败",
            )
            return rc, lines, ""

        # 全部校验通过后原子落盘规范输入、HTML 产物与清单
        _atomic_write_text(archify_dir / "review.explainer.json", explainer_text)
        _atomic_write_text(archify_dir / "base.architecture.json", base_text)
        _atomic_write_text(archify_dir / "head.architecture.json", head_text)
        _atomic_write_text(archify_dir / "merged.architecture.json", merged_text)

        delta_target = archify_dir / "ARCHITECTURE_DELTA.html"
        _atomic_write_text(delta_target, raw_delta_html)

        target = Path(output_path) if output_path else (cdir / "LOGICAL_PLAN.html")
        _atomic_write_text(target, final_html)

        manifest = {
            "schema_version": 1,
            "archify_version": version_salt,
            "truth_envelope": truth_envelope,
            "logical_plan_html_sha256": _sha256_file(target),
            "architecture_delta_html_sha256": _sha256_file(delta_target),
            "unit_ids": sorted(expected_unit_ids),
        }
        _atomic_write_text(
            archify_dir / "view-manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        )

    ok(lines, f"view:已生成 Archify 一页式证据控制台 {target.name} ({lock_info['status']})", "view:渲染成功")
    return 0, lines, final_html


# ---------------------------------------------------------------------------
# 持久化项目模型三态审阅工作台（project / co_creation / change_review）
# ---------------------------------------------------------------------------

MODEL_FEEDBACK_ACTIONS = (
    "annotate",
    "request_research",
    "propose_alternative",
    "confirm_target",
    "resolve_tradeoff",
    "select_candidate",
)
MODEL_FEEDBACK_ACTION_LABELS: dict[str, str] = {
    "annotate": "局部批注",
    "request_research": "发起研究",
    "propose_alternative": "提出替代",
    "confirm_target": "局部确认",
    "resolve_tradeoff": "取舍拍板",
    "select_candidate": "选定候选",
}
MODEL_VIEW_MODE_LABELS: dict[str, str] = {
    "project": "项目模型导览",
    "co_creation": "探索共建工作台",
    "change_review": "变更增量审阅",
}
_MODEL_STATE_META: dict[str, tuple[str, str]] = {
    "PENDING_RESEARCH_MERGE": ("研究结论待合入", "请核对已收集研究发现与反证，决定合入或驳回。"),
    "RESEARCH_IN_PROGRESS": ("阻塞研究进行中", "请等待或回收阻塞研究结果后再推进编译。"),
    "EXPLORATION_REQUIRED": ("待明确目标与证据", "请先核对问题和证据，形成明确变更目标。"),
    "EXPLORATION_COMPLETE": ("探索已收敛", "已有依据支撑探索结论，可直接交付报告无需编译。"),
    "TARGET_DELTA_REQUIRED": ("待编写目标增量", "当前选定候选尚无目标增量操作，请先补齐 delta。"),
    "CHALLENGED_HYPOTHESIS_UNRESOLVED": ("假设存反证待决", "存在被反证挑战的活跃假设，请先核实或取代。"),
    "RECONFIRMATION_REQUIRED": ("依赖变更待重认", "依赖对象已更新，请重新确认受影响目标。"),
    "CONFLICT_RESOLUTION_REQUIRED": ("模型冲突待消解", "检测到模型或候选冲突，请先消解后再编译。"),
    "REBASE_REQUIRED": ("候选基线待对齐", "候选方案基于旧修订，请先对齐最新基线。"),
    "WAITING_DECISION": ("待拍板方案取舍", "请针对开放取舍项选择方案或选定目标候选。"),
    "DRIFT_REVIEW_REQUIRED": ("阻塞漂移待核对", "受影响范围存在阻塞性代码与模型漂移，请先核对。"),
    "DRIFT_DETECTED": ("检测到模型漂移", "请核对代码与持久模型之间的差异项。"),
    "READY_TO_COMPILE": ("可编译计划", "探索与决策无阻塞项，可进入计划编译阶段。"),
    "FUSE_HALTED": ("流程已熔断暂停", "触发安全熔断，编译与下游动作已暂停。"),
}
_FEEDBACK_STATUS_LABELS: dict[str, str] = {
    "open": "待处理",
    "in_research": "研究中",
    "addressed": "已吸纳",
    "addressed_in_delta": "已吸纳",
    "resolved": "已结案",
    "deferred": "已延后",
    "rejected": "已驳回",
    "rejected_with_reason": "已驳回",
}
_VERIFICATION_KIND_ZH: dict[str, str] = {
    "behavior_tested": "行为实测",
    "symbol_verified": "符号核验",
    "file_exists": "结构在盘",
    "structure_checked": "结构在盘",
    "directory_only": "仅目录",
    "command_declared": "仅声明未测",
    "symbol_missing": "符号缺失",
    "stale_hash": "内容漂移",
    "counter_example": "失配/反证",
    "missing_target": "待核实",
}
_DIMENSION_ZH: dict[str, str] = {
    "domains": "业务域",
    "concepts": "概念",
    "architecture_components": "架构组件",
    "architecture_edges": "架构边",
    "scenarios": "代表场景",
    "mechanisms": "核心机制",
    "decisions": "关键决策",
    "contracts": "契约",
    "evidence": "证据",
    "domain": "业务域",
    "concept": "概念",
    "component": "架构组件",
    "edge": "架构边",
    "scenario": "代表场景",
    "mechanism": "核心机制",
    "decision": "关键决策",
    "contract": "契约",
}
_MODEL_WORKBENCH_KIND_PRIORITY = {
    "scenario": 0,
    "mechanism": 1,
    "decision": 2,
    "component": 3,
    "concept": 4,
    "contract": 5,
    "evidence": 6,
    "domain": 7,
}
_MODEL_WORKBENCH_CSS = """
<style id="osmp-model-workbench-styles">
  html, body { box-sizing: border-box; max-width: 100%; overflow-x: clip; }
  *, *::before, *::after { box-sizing: border-box; }
  #osmp-model-bar {
    position: sticky; top: 0; z-index: 9000;
    width: 100%; max-width: 100%; box-sizing: border-box;
    display: flex; flex-wrap: wrap; align-items: center; gap: 8px 10px;
    padding: 10px 14px;
    background: rgba(248, 250, 252, 0.97);
    border-bottom: 1px solid #cbd5e1; color: #0f172a;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    font-size: 14px; line-height: 1.45;
    backdrop-filter: blur(8px);
  }
  [data-theme="dark"] #osmp-model-bar {
    background: rgba(15, 23, 42, 0.96); border-bottom-color: #334155; color: #f1f5f9;
  }
  .osmp-wb-modes, .osmp-wb-actions, .osmp-cand-switcher, .osmp-ev-tier-group {
    display: flex; flex-wrap: wrap; align-items: center; gap: 6px; max-width: 100%;
  }
  .osmp-wb-actions { margin-left: auto; }
  .osmp-wb-badge, .osmp-tier-badge {
    display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px;
    padding: 3px 9px; border-radius: 999px; font-size: 14px; font-weight: 600; line-height: 1.4;
    border: 1px solid #94a3b8; background: #e2e8f0; color: #0f172a;
    max-width: 100%; overflow-wrap: anywhere; white-space: normal;
  }
  [data-theme="dark"] .osmp-wb-badge,
  [data-theme="dark"] .osmp-tier-badge { background: #1e293b; border-color: #475569; color: #f1f5f9; }
  .osmp-wb-mode-project { background: #dbeafe; border-color: #2563eb; color: #1e40af; }
  .osmp-wb-mode-co_creation { background: #fae8ff; border-color: #a21caf; color: #86198f; }
  .osmp-wb-mode-change_review { background: #fef3c7; border-color: #d97706; color: #92400e; }
  [data-theme="dark"] .osmp-wb-mode-project { background: rgba(37, 99, 235, 0.25); color: #bfdbfe; }
  [data-theme="dark"] .osmp-wb-mode-co_creation { background: rgba(162, 28, 175, 0.25); color: #f5d0fe; }
  [data-theme="dark"] .osmp-wb-mode-change_review { background: rgba(217, 119, 6, 0.25); color: #fde68a; }
  .osmp-wb-warn, .osmp-tier-stale { background: #fee2e2; border-color: #dc2626; color: #991b1b; }
  .osmp-wb-ok, .osmp-tier-tested { background: #dcfce7; border-color: #16a34a; color: #166534; }
  .osmp-tier-symbol { background: #dbeafe; border-color: #2563eb; color: #1e40af; }
  .osmp-tier-structure { background: #e0f2fe; border-color: #0284c7; color: #075985; }
  .osmp-tier-unverified { background: #fef3c7; border-color: #d97706; color: #92400e; }
  [data-theme="dark"] .osmp-wb-warn, [data-theme="dark"] .osmp-tier-stale { background: rgba(220, 38, 38, 0.28); color: #fecaca; }
  [data-theme="dark"] .osmp-wb-ok, [data-theme="dark"] .osmp-tier-tested { background: rgba(22, 163, 74, 0.26); color: #bbf7d0; }
  [data-theme="dark"] .osmp-tier-symbol { background: rgba(37, 99, 235, 0.26); color: #bfdbfe; }
  [data-theme="dark"] .osmp-tier-structure { background: rgba(2, 132, 199, 0.26); color: #bae6fd; }
  [data-theme="dark"] .osmp-tier-unverified { background: rgba(217, 119, 6, 0.26); color: #fde68a; }
  .osmp-wb-state-READY_TO_COMPILE, .osmp-wb-state-EXPLORATION_COMPLETE {
    background: #dcfce7; border-color: #16a34a; color: #166534;
  }
  .osmp-wb-state-CONFLICT_RESOLUTION_REQUIRED,
  .osmp-wb-state-DRIFT_REVIEW_REQUIRED,
  .osmp-wb-state-DRIFT_DETECTED,
  .osmp-wb-state-CHALLENGED_HYPOTHESIS_UNRESOLVED,
  .osmp-wb-state-FUSE_HALTED {
    background: #fee2e2; border-color: #dc2626; color: #991b1b;
  }
  .osmp-wb-state-WAITING_DECISION,
  .osmp-wb-state-PENDING_RESEARCH_MERGE,
  .osmp-wb-state-RECONFIRMATION_REQUIRED,
  .osmp-wb-state-REBASE_REQUIRED,
  .osmp-wb-state-TARGET_DELTA_REQUIRED {
    background: #fef3c7; border-color: #d97706; color: #92400e;
  }
  .osmp-wb-ev {
    font-size: 14px; line-height: 1.45; color: #334155;
    max-width: 100%; overflow-wrap: anywhere; white-space: normal;
  }
  [data-theme="dark"] .osmp-wb-ev { color: #cbd5e1; }
  .osmp-bar-btn, .osmp-wb-btn, .osmp-wb-chip, .osmp-wb-link {
    display: inline-flex; align-items: center; gap: 4px;
    border: 1px solid #cbd5e1; background: #ffffff; color: #0f172a;
    border-radius: 6px; padding: 5px 10px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    font-size: 14px; font-weight: 500; line-height: 1.45;
    cursor: pointer; text-decoration: none;
    max-width: 100%; overflow-wrap: anywhere; white-space: normal; text-align: left;
  }
  [data-theme="dark"] .osmp-bar-btn,
  [data-theme="dark"] .osmp-wb-btn,
  [data-theme="dark"] .osmp-wb-chip,
  [data-theme="dark"] .osmp-wb-link {
    background: #1e293b; border-color: #475569; color: #e2e8f0;
  }
  .osmp-bar-btn:disabled, .osmp-wb-btn:disabled { opacity: 0.55; cursor: not-allowed; }
  .osmp-wb-chip.is-active, .osmp-wb-btn.is-active, .osmp-wb-link.is-active {
    border-color: #2563eb; background: #dbeafe; color: #1e3a8a; font-weight: 700;
  }
  [data-theme="dark"] .osmp-wb-chip.is-active,
  [data-theme="dark"] .osmp-wb-btn.is-active,
  [data-theme="dark"] .osmp-wb-link.is-active {
    background: rgba(37, 99, 235, 0.35); border-color: #60a5fa; color: #eff6ff;
  }
  .osmp-wb-primary {
    border: 1px solid #1d4ed8; background: #1d4ed8; color: #ffffff;
    border-radius: 6px; padding: 6px 14px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    font-size: 14px; font-weight: 600; line-height: 1.45;
    cursor: pointer; max-width: 100%; overflow-wrap: anywhere; white-space: normal;
  }
  #osmp-stale-banner {
    width: 100%; max-width: 100%; padding: 10px 14px;
    background: #991b1b; color: #ffffff;
    font-size: 14px; font-weight: 600; line-height: 1.5;
    overflow-wrap: anywhere; white-space: normal;
  }
  #osmp-stale-banner[hidden] { display: none !important; }
  #osmp-workbench-bridge {
    width: calc(100% - 24px); max-width: 1200px; margin: 12px auto 14px;
    display: flex; flex-direction: column; gap: 10px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    font-size: 16px; line-height: 1.55; color: #0f172a;
    overflow-x: clip;
  }
  [data-theme="dark"] #osmp-workbench-bridge { color: #e2e8f0; }
  #osmp-workbench-bridge [hidden],
  #osmp-action-dock [hidden] { display: none !important; }
  .osmp-wb-drawer, .osmp-wb-card {
    border: 1px solid #cbd5e1; border-radius: 10px; padding: 10px 14px;
    background: #f8fafc; color: #0f172a;
    max-width: 100%; box-sizing: border-box;
    font-size: 16px; line-height: 1.55;
    overflow-wrap: anywhere; word-break: break-word;
  }
  [data-theme="dark"] .osmp-wb-drawer,
  [data-theme="dark"] .osmp-wb-card {
    background: #0f172a; border-color: #334155; color: #e2e8f0;
  }
  .osmp-wb-drawer > summary {
    cursor: pointer; font-weight: 600; font-size: 16px; line-height: 1.5;
    overflow-wrap: anywhere; white-space: normal;
  }
  .osmp-wb-drawer p, .osmp-wb-drawer li, .osmp-wb-card p, .osmp-wb-card li {
    font-size: 16px; line-height: 1.55; margin: 6px 0;
  }
  .osmp-wb-drawer h3, .osmp-wb-card h3 {
    margin: 0 0 8px; font-size: 16px; font-weight: 700; line-height: 1.45;
  }
  .osmp-wb-drawer h4, .osmp-wb-card h4 {
    margin: 10px 0 6px; font-size: 16px; font-weight: 600; line-height: 1.45;
  }
  #osmp-discovery { border-left: 4px solid #0d9488; }
  #osmp-tradeoff-cards { border-left: 4px solid #d97706; }
  #osmp-evidence-drawer { border-left: 4px solid #2563eb; }
  .osmp-tradeoff-card {
    border: 1px solid #cbd5e1; border-radius: 8px; padding: 10px 12px;
    background: #ffffff; margin-top: 8px; max-width: 100%;
  }
  [data-theme="dark"] .osmp-tradeoff-card { background: #1e293b; border-color: #475569; }
  .osmp-tradeoff-options { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0; }
  .osmp-option-pill {
    display: inline-flex; flex-direction: column; gap: 2px;
    padding: 8px 12px; border: 1px solid #94a3b8; border-radius: 8px;
    background: #f8fafc; color: #0f172a; font-size: 14px; line-height: 1.45;
    cursor: pointer; max-width: 100%;
  }
  [data-theme="dark"] .osmp-option-pill { background: #0f172a; border-color: #475569; color: #f1f5f9; }
  .osmp-option-pill:has(input:checked) {
    border-color: #2563eb; background: #dbeafe; color: #1e3a8a; font-weight: 600;
  }
  .osmp-ev-item {
    border: 1px solid #cbd5e1; border-radius: 8px; padding: 10px 12px;
    background: #ffffff; margin-top: 8px; font-size: 16px; line-height: 1.55;
  }
  [data-theme="dark"] .osmp-ev-item { background: #1e293b; border-color: #475569; }
  .osmp-ev-item.is-focused { outline: 2px solid #2563eb; outline-offset: 1px; }
  .osmp-quote-raw {
    margin: 6px 0; padding: 8px 10px; border-radius: 6px;
    border-left: 3px solid #94a3b8; background: rgba(148, 163, 184, 0.12);
    white-space: pre-wrap; overflow-wrap: anywhere; font-size: 16px; line-height: 1.55;
  }
  .osmp-wb-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 10px; max-width: 100%; }
  .osmp-wb-label {
    display: block; font-size: 14px; font-weight: 600; color: #475569; margin: 8px 0 4px;
  }
  [data-theme="dark"] .osmp-wb-label { color: #cbd5e1; }
  .osmp-wb-input, .osmp-wb-select, .osmp-wb-textarea {
    width: 100%; max-width: 100%; min-width: 0; padding: 8px 10px; border-radius: 6px;
    border: 1px solid #94a3b8; background: #ffffff; color: #0f172a;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    font-size: 16px; line-height: 1.5;
  }
  [data-theme="dark"] .osmp-wb-input,
  [data-theme="dark"] .osmp-wb-select,
  [data-theme="dark"] .osmp-wb-textarea {
    background: #0f172a; border-color: #64748b; color: #f8fafc;
  }
  .osmp-wb-meta {
    font-size: 14px; line-height: 1.5; color: #334155; margin: 4px 0;
    overflow-wrap: anywhere; white-space: normal;
  }
  [data-theme="dark"] .osmp-wb-meta { color: #cbd5e1; }
  .osmp-wb-code {
    display: block; width: 100%; margin-top: 6px; padding: 8px 10px; border-radius: 6px;
    background: rgba(148, 163, 184, 0.16);
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 14px; line-height: 1.5;
    white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word;
  }
  .osmp-wb-result {
    margin-top: 8px; padding: 8px 10px; border-radius: 6px; font-size: 14px; line-height: 1.5;
    border: 1px solid #cbd5e1; background: #f1f5f9; color: #0f172a;
    overflow-wrap: anywhere; white-space: normal;
  }
  .osmp-wb-result.is-error { border-color: #dc2626; background: #fee2e2; color: #991b1b; }
  .osmp-wb-result.is-ok { border-color: #16a34a; background: #dcfce7; color: #166534; }
  .osmp-table-wrap { width: 100%; overflow-x: auto; margin-top: 8px; }
  .osmp-wb-table { width: 100%; border-collapse: collapse; font-size: 16px; line-height: 1.5; }
  .osmp-wb-table th { font-size: 14px; font-weight: 700; }
  .osmp-wb-table th, .osmp-wb-table td {
    padding: 8px 10px; border: 1px solid #cbd5e1; vertical-align: top; text-align: left;
    white-space: normal; overflow-wrap: anywhere; word-break: break-word;
  }
  [data-theme="dark"] .osmp-wb-table th, [data-theme="dark"] .osmp-wb-table td { border-color: #475569; }
  #osmp-action-dock {
    position: fixed; right: 16px; bottom: 16px; z-index: 9100;
    display: flex; flex-direction: column; align-items: flex-end; gap: 8px;
    max-width: min(460px, calc(100vw - 24px));
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    font-size: 16px; line-height: 1.5;
  }
  #osmp-feedback-panel {
    width: min(460px, calc(100vw - 24px)); max-height: 76vh; overflow-y: auto;
    box-shadow: 0 10px 30px rgba(15, 23, 42, 0.22);
    background: #ffffff; border: 1px solid #64748b; border-radius: 12px; padding: 14px;
  }
  [data-theme="dark"] #osmp-feedback-panel { background: #0f172a; border-color: #64748b; color: #f1f5f9; }
  #osmp-dock-toggle {
    box-shadow: 0 6px 18px rgba(15, 23, 42, 0.18);
    border-radius: 999px; padding: 9px 16px; font-size: 14px; font-weight: 700;
  }
  .osmp-fb-item {
    border-top: 1px dashed #cbd5e1; padding: 8px 0; font-size: 16px; line-height: 1.5;
  }
  [data-theme="dark"] .osmp-fb-item { border-top-color: #475569; }
  .osmp-fb-status-open { background: #fef3c7; border-color: #d97706; color: #92400e; }
  .osmp-fb-status-in_research { background: #dbeafe; border-color: #2563eb; color: #1e40af; }
  .osmp-fb-status-addressed, .osmp-fb-status-addressed_in_delta, .osmp-fb-status-resolved {
    background: #dcfce7; border-color: #16a34a; color: #166534;
  }
  .osmp-fb-status-rejected, .osmp-fb-status-rejected_with_reason {
    background: #fee2e2; border-color: #dc2626; color: #991b1b;
  }
  details.osmp-legend-bar, details.osmp-full-diff {
    margin: 16px auto 22px; max-width: 1200px; width: calc(100% - 24px); padding: 10px 14px;
    border: 1px solid #cbd5e1; border-radius: 8px;
    font-size: 16px; line-height: 1.55;
    background: rgba(248, 250, 252, 0.85); color: #0f172a;
  }
  [data-theme="dark"] details.osmp-legend-bar, [data-theme="dark"] details.osmp-full-diff {
    background: rgba(15, 23, 42, 0.78); border-color: #475569; color: #e2e8f0;
  }
  details.osmp-legend-bar > summary, details.osmp-full-diff > summary {
    cursor: pointer; font-weight: 600; font-size: 16px; overflow-wrap: anywhere; white-space: normal;
  }
  .osmp-legend-inner, .osmp-collapsible-body {
    margin-top: 8px; display: flex; flex-direction: column; gap: 8px;
  }
  .osmp-legend-inner[hidden], .osmp-collapsible-body[hidden] { display: none !important; }
  .osmp-legend-bar-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .osmp-legend-inner code {
    width: 100%; display: block; padding: 8px 10px; border-radius: 6px;
    background: rgba(148, 163, 184, 0.16);
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 14px; line-height: 1.5;
    white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word;
  }
  section.panel.osmp-focused { outline: 2px solid #2563eb; outline-offset: 2px; }
  svg .osmp-arch-focused { outline: 2px solid #2563eb; filter: drop-shadow(0 0 6px rgba(37, 99, 235, 0.78)); }
  #osmp-delta-dialog { width: min(96vw, 1360px); height: min(90vh, 880px); padding: 0; border: 1px solid #475569; border-radius: 10px; }
  #osmp-delta-dialog header {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px;
    padding: 8px 12px; border-bottom: 1px solid #cbd5e1; font-size: 16px; font-weight: 600; line-height: 1.4;
  }
  #osmp-delta-frame { width: 100%; height: calc(100% - 52px); border: 0; display: block; }
  #osmp-cmd-receipt {
    margin: 6px auto 0; max-width: 1200px; padding: 8px 12px; border: 1px solid #cbd5e1; border-radius: 6px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 14px; line-height: 1.5;
    white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word;
  }
  #osmp-cmd-receipt[hidden] { display: none !important; }
  #osmp-fb-cmd-preview:empty { display: none; }
  .ask-button, .js .ask-button.interactive, .ask-floating, [data-follow-up-ui], #explainer-follow-up-dialog, .follow-up-bar, [aria-controls^="explainer-follow-up-"], .follow-up-controls, .ask-dialog { display: none !important; }
  #osmp-workbench-bridge a, #osmp-model-bar a { overflow-wrap: anywhere; word-break: break-word; }
  @media (max-width: 768px) {
    #osmp-model-bar { padding: 8px; gap: 6px; flex-wrap: wrap; overflow-x: clip; }
    .osmp-wb-actions { margin-left: 0; width: 100%; }
    #osmp-workbench-bridge { width: calc(100% - 16px); margin: 8px auto 12px; overflow-x: clip; }
    .osmp-wb-drawer, .osmp-wb-card { padding: 10px; }
    .osmp-tradeoff-options { flex-direction: column; }
    .osmp-option-pill { width: 100%; }
    #osmp-action-dock { left: 8px; right: 8px; bottom: 8px; width: auto; max-width: calc(100vw - 16px); align-items: stretch; }
    #osmp-feedback-panel { width: 100%; max-width: 100%; max-height: 68vh; }
    #osmp-dock-toggle { align-self: flex-end; }
    details.osmp-legend-bar, details.osmp-full-diff { width: calc(100% - 16px); padding: 10px; }
  }
</style>
"""

_MODEL_WORKBENCH_JS = r"""
<script id="osmp-model-workbench-runtime">
(function () {
  var dataEl = document.getElementById("osmp-model-projection-data");
  if (!dataEl) return;
  var DATA = JSON.parse(dataEl.textContent || "{}");
  var LIVE = window.__OSMP_MODEL_REVIEW__ || null;
  var NAV = DATA.navigation || {};
  var OBJECTS = NAV.objects || {};
  var OBJECT_HASHES = DATA.object_hashes || {};
  var ACTIVE_CID = String(DATA.review_candidate_id || "");
  var CHANGE_KEY = String(DATA.change_id || DATA.change_dir || DATA.root || "");
  var MODE_KEY = String(DATA.mode || "project");
  var STORAGE_KEY = JSON.stringify(["osmp:model", CHANGE_KEY, MODE_KEY, ACTIVE_CID, DATA.model_revision || "", DATA.target_revision || ""]);
  var STATUS_ZH = {
    open: "待处理",
    in_research: "研究中",
    addressed: "已吸纳",
    addressed_in_delta: "已吸纳",
    resolved: "已结案",
    deferred: "已延后",
    rejected: "已驳回",
    rejected_with_reason: "已驳回"
  };

  function draftStorageKey(oid) {
    return JSON.stringify(["osmp:model-draft", CHANGE_KEY, MODE_KEY, ACTIVE_CID, String(oid || "")]);
  }

  function loadDraft(oid) {
    try {
      return localStorage.getItem(draftStorageKey(oid)) || "";
    } catch (_e) {
      return "";
    }
  }

  function saveDraft(oid, text) {
    try {
      var k = draftStorageKey(oid);
      if (text) localStorage.setItem(k, String(text));
      else localStorage.removeItem(k);
    } catch (_e) {}
  }

  function feedbackStatusOf(entry) {
    return String((entry && (entry.resolution_status || entry.lifecycle_status || entry.status)) || "open");
  }

  var state = {
    focusId: DATA.initial_focus_id || "",
    stale: false,
    showAllCandidates: false,
    feedbackLog: (DATA.feedback || []).map(function (entry) {
      return Object.assign({ status: feedbackStatusOf(entry), resolution_status: feedbackStatusOf(entry), review_candidate_id: String(entry.review_candidate_id || "") }, entry);
    })
  };
  try {
    var saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    if (!LIVE && saved && Array.isArray(saved.feedbackLog)) {
      saved.feedbackLog.slice(-20).forEach(function (item) {
        if (String(item.review_candidate_id || "") === ACTIVE_CID) state.feedbackLog.push(item);
      });
    }
  } catch (_e) {}

  function saveLocal() {
    try {
      if (!LIVE) localStorage.setItem(STORAGE_KEY, JSON.stringify({
        feedbackLog: state.feedbackLog.filter(function (item) {
          return item.status === "离线待执行" && String(item.review_candidate_id || "") === ACTIVE_CID;
        }).slice(-20)
      }));
    } catch (_e) {}
  }

  function copyWithFallback(text) {
    var receipt = document.getElementById("osmp-cmd-receipt");
    if (receipt) {
      receipt.hidden = false;
      var code = receipt.querySelector("code");
      if (code) code.textContent = text;
    }
    var done = false;
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      done = document.execCommand("copy");
      document.body.removeChild(ta);
    } catch (_e) {}
    if (!done && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).catch(function () {});
    }
    return done;
  }

  function syncDetailsAccessibility(detailsEl) {
    if (!detailsEl) return;
    var isOpen = !!detailsEl.open;
    var bodies = detailsEl.querySelectorAll(".osmp-legend-inner, .osmp-collapsible-body");
    for (var i = 0; i < bodies.length; i++) {
      bodies[i].hidden = !isOpen;
    }
    if (detailsEl.id !== "osmp-offline-tools" && detailsEl.id !== "osmp-model-full-diff") return;
    var controls = detailsEl.querySelectorAll("button, input, select, textarea, a[href]");
    for (var j = 0; j < controls.length; j++) {
      var el = controls[j];
      if (el.tagName === "A") {
        if (isOpen) {
          el.removeAttribute("tabindex");
          el.removeAttribute("aria-disabled");
          el.removeAttribute("aria-hidden");
        } else {
          el.setAttribute("tabindex", "-1");
          el.setAttribute("aria-disabled", "true");
          el.setAttribute("aria-hidden", "true");
        }
      } else {
        el.disabled = !isOpen;
        if (isOpen) {
          el.removeAttribute("tabindex");
          el.removeAttribute("aria-hidden");
        } else {
          el.setAttribute("tabindex", "-1");
          el.setAttribute("aria-hidden", "true");
        }
      }
    }
  }

  function syncOfflineToolsAccessibility() {
    syncDetailsAccessibility(document.getElementById("osmp-offline-tools"));
  }

  function showStaleBanner(msg) {
    state.stale = true;
    var banner = document.getElementById("osmp-stale-banner");
    if (banner) {
      banner.hidden = false;
      banner.textContent = msg;
    }
  }

  function highlightDomForObject(oid, shouldScroll) {
    document.querySelectorAll("section.panel.osmp-focused").forEach(function (el) { el.classList.remove("osmp-focused"); });
    document.querySelectorAll("svg .osmp-arch-focused").forEach(function (el) { el.classList.remove("osmp-arch-focused"); });
    document.querySelectorAll(".osmp-ev-item.is-focused").forEach(function (el) { el.classList.remove("is-focused"); });
    var obj = oid ? OBJECTS[oid] : null;
    if (!obj) return;
    var panelEl = null;
    if (Array.isArray(obj.panel_ids) && obj.panel_ids.length) {
      panelEl = document.getElementById(obj.panel_ids[0]);
      if (panelEl) panelEl.classList.add("osmp-focused");
    }
    if (obj.arch_component_id) {
      var cid = obj.arch_component_id;
      var nodes = document.querySelectorAll('svg [data-node-id="' + cid + '"]');
      for (var i = 0; i < nodes.length; i++) nodes[i].classList.add("osmp-arch-focused");
      var byId = document.getElementById(cid);
      if (byId && byId.closest && byId.closest("svg")) byId.classList.add("osmp-arch-focused");
    }
    document.querySelectorAll(".osmp-ev-item[data-ev-owner]").forEach(function (evCard) {
      if (evCard.getAttribute("data-ev-owner") === oid) evCard.classList.add("is-focused");
    });
    if (shouldScroll && panelEl && panelEl.scrollIntoView) {
      panelEl.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function updateActionFields() {
    var actionEl = document.getElementById("osmp-fb-action");
    var tdWrap = document.getElementById("osmp-fb-tradeoff-fields");
    if (!actionEl || !tdWrap) return;
    var act = String(actionEl.value || "annotate");
    var needExtra = (act === "resolve_tradeoff" || act === "select_candidate");
    tdWrap.hidden = !needExtra;
    var tdInput = document.getElementById("osmp-fb-tradeoff-id");
    var optInput = document.getElementById("osmp-fb-chosen-option");
    if (act === "select_candidate" && optInput && !optInput.value && ACTIVE_CID) {
      optInput.value = ACTIVE_CID;
    }
    if (tdInput) tdInput.placeholder = act === "select_candidate" ? "关联取舍 ID（可选）" : "取舍 ID（tradeoff_id）";
  }

  function buildFeedbackPayload() {
    var actionEl = document.getElementById("osmp-fb-action");
    var contribEl = document.getElementById("osmp-fb-contributor");
    var quoteEl = document.getElementById("osmp-fb-quote");
    var tdEl = document.getElementById("osmp-fb-tradeoff-id");
    var optEl = document.getElementById("osmp-fb-chosen-option");
    var act = actionEl ? String(actionEl.value || "annotate") : "annotate";
    var oid = state.focusId || (act === "select_candidate" ? ACTIVE_CID : "");
    var payload = {
      action: act,
      object_id: oid,
      base_revision: String(DATA.model_revision || ""),
      target_revision: DATA.target_revision || "",
      review_candidate_id: ACTIVE_CID,
      raw_quote: quoteEl ? String(quoteEl.value || "") : "",
      contributor: contribEl ? String(contribEl.value || "").trim() : "",
      mode: MODE_KEY
    };
    if (oid && OBJECT_HASHES[oid]) {
      payload.expected_content_sha256 = String(OBJECT_HASHES[oid]);
    }
    if (act === "resolve_tradeoff") {
      if (tdEl && tdEl.value.trim()) payload.tradeoff_id = tdEl.value.trim();
      if (optEl && optEl.value.trim()) payload.chosen_option = optEl.value.trim();
    } else if (act === "select_candidate") {
      var targetCid = (optEl && optEl.value.trim()) || ACTIVE_CID || oid;
      if (targetCid) {
        payload.review_candidate_id = targetCid;
        payload.object_id = targetCid;
      }
      if (tdEl && tdEl.value.trim()) payload.tradeoff_id = tdEl.value.trim();
    }
    return payload;
  }

  function feedbackDraft() {
    return LIVE ? "" : JSON.stringify(buildFeedbackPayload(), null, 2);
  }

  function renderFeedbackHistory() {
    var box = document.getElementById("osmp-fb-history");
    if (!box) return;
    box.textContent = "";
    var filtered = state.feedbackLog.filter(function (item) {
      var itemCid = String(item.review_candidate_id || "").trim();
      return state.showAllCandidates || !itemCid || itemCid === ACTIVE_CID.trim();
    });
    if (!filtered.length) {
      var empty = document.createElement("div");
      empty.className = "osmp-wb-meta";
      empty.textContent = "当前候选暂无反馈记录。";
      box.appendChild(empty);
      return;
    }
    filtered.slice(-10).reverse().forEach(function (item) {
      var row = document.createElement("div");
      row.className = "osmp-fb-item";
      var st = feedbackStatusOf(item);
      var badge = document.createElement("span");
      badge.className = "osmp-wb-badge osmp-fb-status-" + st;
      badge.textContent = STATUS_ZH[st] || st;
      row.appendChild(badge);
      var meta = document.createElement("span");
      meta.className = "osmp-wb-meta";
      var candTag = item.review_candidate_id ? (" [候选:" + item.review_candidate_id + "]") : " [基线]";
      meta.textContent = " [" + (item.action || "-") + "] " + (item.object_id || "-") + candTag + " (" + (item.contributor || "-") + ")";
      row.appendChild(meta);
      var quote = document.createElement("div");
      quote.className = "osmp-quote-raw";
      quote.textContent = String(item.raw_quote || "");
      row.appendChild(quote);
      if (item.resolution_note) {
        var note = document.createElement("div");
        note.className = "osmp-wb-meta";
        note.textContent = "结案说明：" + String(item.resolution_note);
        row.appendChild(note);
      }
      box.appendChild(row);
    });
  }

  function renderDockMeta() {
    var targetEl = document.getElementById("osmp-fb-target");
    var previewEl = document.getElementById("osmp-fb-cmd-preview");
    var obj = state.focusId ? OBJECTS[state.focusId] : null;
    if (targetEl) {
      var hashStr = obj ? String(OBJECT_HASHES[obj.id] || "") : "";
      var parts = [
        obj ? (obj.name + " [" + obj.id + "]") : "未选择模型对象",
        "模式: " + MODE_KEY,
        "候选: " + (ACTIVE_CID || "基线"),
        "rev: " + (String(DATA.model_revision || "").slice(0, 12) || "unknown")
      ];
      if (hashStr) parts.push("sha: " + hashStr.slice(0, 12));
      targetEl.textContent = parts.join(" · ");
    }
    if (previewEl) previewEl.textContent = feedbackDraft();
  }

  function showFeedbackResult(msg, isError) {
    var box = document.getElementById("osmp-fb-result");
    if (!box) return;
    box.hidden = false;
    box.classList.toggle("is-error", !!isError);
    box.classList.toggle("is-ok", !isError);
    box.textContent = msg;
  }

  function selectFocus(oid, opts) {
    opts = opts || {};
    var quoteEl = document.getElementById("osmp-fb-quote");
    if (state.focusId !== oid) {
      if (quoteEl) saveDraft(state.focusId, quoteEl.value);
      state.focusId = oid || "";
      if (quoteEl) quoteEl.value = loadDraft(state.focusId);
      var resBox = document.getElementById("osmp-fb-result");
      if (resBox) resBox.hidden = true;
    }
    var selectEl = document.getElementById("osmp-object-select");
    if (selectEl && selectEl.value !== state.focusId) selectEl.value = state.focusId;
    renderDockMeta();
    renderFeedbackHistory();
    if (state.focusId) highlightDomForObject(state.focusId, !!opts.scroll);
  }

  function postFeedbackPayload(payload, triggerBtn, onSuccess) {
    if (LIVE && LIVE.feedbackUrl) {
      if (triggerBtn) triggerBtn.disabled = true;
      fetch(LIVE.feedbackUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-OSMP-Token": LIVE.token || ""
        },
        body: JSON.stringify(payload)
      }).then(function (resp) {
        return resp.json().catch(function () { return {}; }).then(function (body) {
          return { status: resp.status, body: body };
        });
      }).then(function (res) {
        if (res.status === 409) {
          var errMsg = (res.body && (res.body.error || res.body.message)) || "STALE_REVISION: 模型基线已变更，过期提交被拒绝";
          showStaleBanner(errMsg);
          showFeedbackResult(errMsg, true);
          return;
        }
        if (res.status < 200 || res.status >= 300) {
          var badMsg = (res.body && (res.body.error || res.body.message)) || ("提交失败: HTTP " + res.status);
          showFeedbackResult(badMsg, true);
          return;
        }
        state.feedbackLog.push(Object.assign({ status: "open", resolution_status: "open" }, payload));
        renderFeedbackHistory();
        if (onSuccess) onSuccess(res.body);
      }).catch(function () {
        copyWithFallback(JSON.stringify(payload, null, 2));
        showFeedbackResult("网络异常，已在回执框保留本次提交载荷。", true);
      }).finally(function () {
        if (triggerBtn) triggerBtn.disabled = false;
      });
      return;
    }
    var draftText = JSON.stringify(payload, null, 2);
    state.feedbackLog.push(Object.assign({ status: "离线待执行", resolution_status: "open" }, payload));
    saveLocal();
    renderFeedbackHistory();
    copyWithFallback(draftText);
    showFeedbackResult("离线模式：已生成并复制提交载荷至命令回执框。", false);
    if (onSuccess) onSuccess(null);
  }

  function submitModelFeedback() {
    var p = buildFeedbackPayload();
    var previewEl = document.getElementById("osmp-fb-cmd-preview");
    if (previewEl) previewEl.textContent = feedbackDraft();
    if (!p.object_id) { showFeedbackResult("请先选择一个目标对象或候选 ID。", true); return; }
    if (!p.contributor) { showFeedbackResult("请填写贡献者标识（contributor）。", true); return; }
    if (!p.raw_quote.trim()) { showFeedbackResult("请填写决策原话或说明（raw_quote）。", true); return; }
    if (p.action === "resolve_tradeoff" && !p.chosen_option) {
      showFeedbackResult("取舍拍板必须填写 chosen_option。", true);
      return;
    }
    var submitBtn = document.getElementById("osmp-fb-submit");
    postFeedbackPayload(p, submitBtn, function () {
      saveDraft(p.object_id, "");
      showFeedbackResult("已提交 [" + p.action + "] 并绑定候选 " + (p.review_candidate_id || "基线") + " 与修订 " + p.base_revision.slice(0, 12) + "。", false);
    });
  }

  function toggleActionDock(forceOpen) {
    var panel = document.getElementById("osmp-feedback-panel");
    var toggle = document.getElementById("osmp-dock-toggle");
    var barBtn = document.getElementById("osmp-toggle-dock");
    if (!panel) return;
    var nextOpen = typeof forceOpen === "boolean" ? forceOpen : panel.hidden;
    panel.hidden = !nextOpen;
    if (toggle) toggle.setAttribute("aria-expanded", nextOpen ? "true" : "false");
    if (barBtn) barBtn.setAttribute("aria-expanded", nextOpen ? "true" : "false");
  }

  function loadDeltaFrame() {
    var frame = document.getElementById("osmp-delta-frame");
    var src = document.getElementById("osmp-delta-gz");
    if (!frame || !src || frame.getAttribute("data-loaded")) return;
    frame.setAttribute("data-loaded", "1");
    if (typeof DecompressionStream !== "function") {
      frame.srcdoc = "<p style='font:14px sans-serif;padding:16px'>当前浏览器不支持 DecompressionStream，请直接打开旁路 architecture-delta.html 文件。</p>";
      return;
    }
    var bin = atob(src.textContent.trim());
    var bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).text().then(function (html) {
      frame.srcdoc = html;
    });
  }

  document.addEventListener("change", function (ev) {
    var t = ev.target;
    if (!t) return;
    if (t.id === "osmp-object-select") {
      selectFocus(t.value, { scroll: true });
      return;
    }
    if (t.id === "osmp-fb-action") {
      updateActionFields();
      renderDockMeta();
      return;
    }
    if (t.id === "osmp-candidate-select" && t.value) {
      var targetUrl = "?candidate=" + encodeURIComponent(t.value) + "&mode=" + encodeURIComponent(MODE_KEY);
      if (window.location) window.location.href = targetUrl;
      return;
    }
    if (t.id === "osmp-show-all-cand-feedback") {
      state.showAllCandidates = !!t.checked;
      renderFeedbackHistory();
    }
  });

  document.addEventListener("input", function (ev) {
    var t = ev.target;
    if (!t) return;
    if (t.id === "osmp-fb-quote") {
      saveDraft(state.focusId, t.value);
      renderDockMeta();
    } else if (t.id === "osmp-fb-contributor" || t.id === "osmp-fb-tradeoff-id" || t.id === "osmp-fb-chosen-option") {
      renderDockMeta();
    }
  });

  document.addEventListener("click", function (ev) {
    var t = ev.target;
    if (!t) return;
    var focusBtn = t.closest && t.closest("[data-osmp-focus]");
    if (focusBtn) {
      selectFocus(focusBtn.getAttribute("data-osmp-focus"), { scroll: true });
      return;
    }
    var selCandBtn = t.closest && t.closest("[data-osmp-select-candidate]");
    if (selCandBtn) {
      var cid = selCandBtn.getAttribute("data-osmp-select-candidate") || "";
      var contribEl = document.getElementById("osmp-fb-contributor");
      var contrib = (contribEl && contribEl.value.trim()) || "human";
      var candList = DATA.candidates || [];
      var targetRev = DATA.target_revision || "";
      for (var i = 0; i < candList.length; i++) {
        if (candList[i].candidate_id === cid && candList[i].target_revision) targetRev = candList[i].target_revision;
      }
      var selPayload = {
        action: "select_candidate",
        object_id: cid,
        review_candidate_id: cid,
        raw_quote: "选定候选方案 " + cid,
        contributor: contrib,
        base_revision: String(DATA.model_revision || ""),
        target_revision: targetRev,
        mode: MODE_KEY
      };
      toggleActionDock(true);
      postFeedbackPayload(selPayload, selCandBtn, function () {
        showFeedbackResult("已提交选定候选方案：" + cid, false);
      });
      return;
    }
    var resolveBtn = t.closest && t.closest("[data-osmp-resolve-tradeoff]");
    if (resolveBtn) {
      var tdId = resolveBtn.getAttribute("data-osmp-resolve-tradeoff") || "";
      var card = resolveBtn.closest(".osmp-tradeoff-card");
      var chosenEl = card ? card.querySelector('input[type="radio"]:checked') : null;
      var quoteInput = card ? card.querySelector("[data-tradeoff-quote]") : null;
      var targetObj = (card && card.getAttribute("data-tradeoff-target")) || tdId;
      var chosenOpt = chosenEl ? String(chosenEl.value || "") : "";
      var quoteTxt = quoteInput ? String(quoteInput.value || "").trim() : "";
      var cEl = document.getElementById("osmp-fb-contributor");
      var contributor = (cEl && cEl.value.trim()) || "human";
      toggleActionDock(true);
      if (!chosenOpt) { showFeedbackResult("请先选择一个取舍选项。", true); return; }
      if (!quoteTxt) { showFeedbackResult("请填写拍板决策原话。", true); return; }
      var tdPayload = {
        action: "resolve_tradeoff",
        tradeoff_id: tdId,
        object_id: targetObj,
        chosen_option: chosenOpt,
        raw_quote: quoteTxt,
        contributor: contributor,
        review_candidate_id: ACTIVE_CID,
        base_revision: String(DATA.model_revision || ""),
        target_revision: DATA.target_revision || "",
        mode: MODE_KEY
      };
      postFeedbackPayload(tdPayload, resolveBtn, function () {
        showFeedbackResult("已提交取舍拍板 [" + tdId + "] -> " + chosenOpt, false);
      });
      return;
    }
    if (t.id === "osmp-dock-toggle" || t.id === "osmp-toggle-dock") { toggleActionDock(); return; }
    if (t.id === "osmp-dock-close") { toggleActionDock(false); return; }
    if (t.id === "osmp-fb-submit") { submitModelFeedback(); return; }
    if (t.id === "osmp-open-delta") {
      var dd = document.getElementById("osmp-delta-dialog");
      if (dd && dd.showModal) dd.showModal();
      loadDeltaFrame();
      return;
    }
    if (t.id === "osmp-close-delta") {
      var dd2 = document.getElementById("osmp-delta-dialog");
      if (dd2 && dd2.close) dd2.close();
      return;
    }
    if (t.id === "osmp-toggle-offline") {
      var ot = document.getElementById("osmp-offline-tools");
      if (ot) {
        ot.open = !ot.open;
        syncOfflineToolsAccessibility();
        if (ot.open && ot.scrollIntoView) ot.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
      return;
    }
    if (t.id === "osmp-copy-cmd") {
      var pre = document.getElementById("osmp-sign-cmd-preview");
      if (pre) copyWithFallback(pre.textContent || "");
    }
  });

  var offlineEl = document.getElementById("osmp-offline-tools");
  if (offlineEl) offlineEl.addEventListener("toggle", syncOfflineToolsAccessibility);
  var fullDiffEl = document.getElementById("osmp-model-full-diff");
  if (fullDiffEl) fullDiffEl.addEventListener("toggle", function () { syncDetailsAccessibility(fullDiffEl); });

  var submitEl = document.getElementById("osmp-fb-submit");
  if (submitEl) submitEl.textContent = LIVE ? "提交反馈" : "复制反馈草稿";
  var initQuote = document.getElementById("osmp-fb-quote");
  if (initQuote && state.focusId) initQuote.value = loadDraft(state.focusId);
  syncOfflineToolsAccessibility();
  syncDetailsAccessibility(fullDiffEl);
  updateActionFields();
  renderDockMeta();
  renderFeedbackHistory();
  if (state.focusId && OBJECTS[state.focusId]) {
    highlightDomForObject(state.focusId, false);
  }
})();
</script>
"""


def validate_model_feedback_payload(
    payload: dict,
    *,
    current_revision: str,
    current_object_hashes: dict[str, str] | None = None,
    valid_object_ids: set[str] | None = None,
) -> tuple[bool, int, str, dict]:
    """校验局部模型反馈载荷；过期基线修订或对象版本统一返回 409 拒绝。"""
    if not isinstance(payload, dict):
        return False, 400, "INVALID_PAYLOAD: 反馈载荷必须为 JSON 对象", {}

    action = str(payload.get("action") or "").strip()
    if action not in MODEL_FEEDBACK_ACTIONS:
        return (
            False,
            400,
            f"INVALID_ACTION: 不支持的动作 {action!r}，允许值为 {', '.join(MODEL_FEEDBACK_ACTIONS)}",
            {},
        )

    object_id = str(payload.get("object_id") or "").strip()
    if not object_id:
        return False, 400, "MISSING_OBJECT_ID: 必须指定 object_id", {}
    if (
        valid_object_ids is not None
        and action not in ("select_candidate", "resolve_tradeoff")
        and object_id not in valid_object_ids
    ):
        return False, 400, f"UNKNOWN_OBJECT_ID: 未找到模型对象 {object_id}", {}

    raw_quote = str(payload.get("raw_quote") or "")
    if not raw_quote.strip():
        return False, 400, "MISSING_RAW_QUOTE: 必须填写原始意见 raw_quote", {}

    contributor = str(payload.get("contributor") or "").strip()
    if not contributor:
        return False, 400, "MISSING_CONTRIBUTOR: 必须填写贡献者 contributor", {}

    base_revision = str(payload.get("base_revision") or "").strip()
    expected_rev = str(current_revision or "").strip()
    if not base_revision:
        return False, 400, "MISSING_BASE_REVISION: 必须提供 base_revision", {}
    if expected_rev and base_revision != expected_rev:
        return (
            False,
            409,
            "STALE_REVISION: 模型基线已变更，过期反馈被拒绝",
            {
                "object_id": object_id,
                "base_revision": base_revision,
                "current_revision": expected_rev,
            },
        )

    expected_obj_sha = str(payload.get("expected_content_sha256") or "").strip()
    if expected_obj_sha and current_object_hashes is not None:
        cur_sha = str(current_object_hashes.get(object_id) or "").strip()
        if cur_sha and expected_obj_sha != cur_sha:
            return (
                False,
                409,
                "STALE_OBJECT_VERSION: 目标对象内容已变更，过期反馈被拒绝",
                {
                    "object_id": object_id,
                    "expected_content_sha256": expected_obj_sha,
                    "current_content_sha256": cur_sha,
                },
            )

    normalized: dict = {
        "action": action,
        "object_id": object_id,
        "raw_quote": raw_quote,
        "contributor": contributor,
        "base_revision": base_revision,
    }
    if expected_obj_sha:
        normalized["expected_content_sha256"] = expected_obj_sha
    for opt_key in (
        "note",
        "research_question",
        "alternative_summary",
        "decision_ref",
        "candidate_id",
        "review_candidate_id",
        "target_revision",
        "tradeoff_id",
        "chosen_option",
        "option",
        "blocking",
        "kind",
        "target_field",
        "mode",
    ):
        if opt_key in payload and payload.get(opt_key) is not None:
            val = payload.get(opt_key)
            normalized[opt_key] = str(val).strip() if isinstance(val, str) else val
    return True, 200, "OK", normalized


def inject_model_live_session(
    html_text: str,
    *,
    session_token: str,
    model_revision: str,
    endpoint: str = "/api/model-feedback",
    mode: str = "project",
) -> str:
    """供 osmp review 在 HTTP 响应内存中注入实时回流会话配置（严禁落盘 token）。"""
    cfg = {
        "token": str(session_token),
        "modelRevision": str(model_revision),
        "model_revision": str(model_revision),
        "feedbackUrl": str(endpoint),
        "feedback_url": str(endpoint),
        "mode": str(mode),
    }
    inject_tag = f'<script id="osmp-model-live-session">window.__OSMP_MODEL_REVIEW__ = {_safe_json_for_script(cfg)};</script>'
    if "</head>" in html_text:
        return html_text.replace("</head>", f"{inject_tag}\n</head>", 1)
    if "</HEAD>" in html_text:
        return html_text.replace("</HEAD>", f"{inject_tag}\n</HEAD>", 1)
    return f"{inject_tag}\n{html_text}"


def _compute_object_content_hashes(navigation: dict) -> dict[str, str]:
    objects = navigation.get("objects") if isinstance(navigation.get("objects"), dict) else {}
    hashes: dict[str, str] = {}
    for oid, obj in sorted(objects.items()):
        if not isinstance(obj, dict):
            continue
        prov = obj.get("provenance") if isinstance(obj.get("provenance"), dict) else {}
        prov_sha = str(obj.get("object_digest") or prov.get("content_sha256") or "").strip()
        if prov_sha:
            hashes[str(oid)] = prov_sha
            continue
        canonical = {
            "id": str(obj.get("id") or oid),
            "kind": str(obj.get("kind") or ""),
            "name": str(obj.get("name") or ""),
            "evidence_status": str(obj.get("evidence_status") or ""),
            "diff_status": str(obj.get("diff_status") or ""),
            "related_ids": list(obj.get("related_ids") or []),
            "path": str(prov.get("path") or ""),
        }
        hashes[str(oid)] = _sha256_text(json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return hashes


def _compact_navigation_for_embed(navigation: dict) -> dict:
    raw_objects = navigation.get("objects") if isinstance(navigation.get("objects"), dict) else {}
    compact_objects: dict[str, dict] = {}
    for oid, obj in sorted(raw_objects.items()):
        if not isinstance(obj, dict):
            continue
        trace = obj.get("trace") if isinstance(obj.get("trace"), dict) else {}
        prov = obj.get("provenance") if isinstance(obj.get("provenance"), dict) else {}
        compact_objects[str(oid)] = {
            "id": str(obj.get("id") or oid),
            "kind": str(obj.get("kind") or "unknown"),
            "name": str(obj.get("name") or oid),
            "panel_ids": list(obj.get("panel_ids") or []),
            "arch_component_id": obj.get("arch_component_id"),
            "source_id": obj.get("source_id"),
            "evidence_status": str(obj.get("evidence_status") or "missing"),
            "evidence_label": str(obj.get("evidence_label") or "缺证据"),
            "diff_status": str(obj.get("diff_status") or "unchanged"),
            "path": str(obj.get("path") or prov.get("path") or prov.get("origin") or ""),
            "detail": str(obj.get("detail") or ""),
            "related_ids": list(obj.get("related_ids") or []),
            "breadcrumbs": list(obj.get("breadcrumbs") or []),
            "trace": {
                "scenarios": [str(x["id"]) for x in (trace.get("scenarios") or []) if isinstance(x, dict) and x.get("id")],
                "mechanisms": [str(x["id"]) for x in (trace.get("mechanisms") or []) if isinstance(x, dict) and x.get("id")],
                "components": [str(x["id"]) for x in (trace.get("components") or []) if isinstance(x, dict) and x.get("id")],
                "contracts": [str(x["id"]) for x in (trace.get("contracts") or []) if isinstance(x, dict) and x.get("id")],
                "decisions": [str(x["id"]) for x in (trace.get("decisions") or []) if isinstance(x, dict) and x.get("id")],
                "evidence": [str(x["id"]) for x in (trace.get("evidence") or []) if isinstance(x, dict) and x.get("id")],
            },
        }
    return {
        "objects": compact_objects,
        "questions": list(navigation.get("questions") or []),
        "roundtrip_chains": list(navigation.get("roundtrip_chains") or []),
    }


def _extract_fork_highlights(explainer_doc: dict) -> list[dict]:
    highlights: list[dict] = []
    for panel in explainer_doc.get("panels") or []:
        if not isinstance(panel, dict):
            continue
        pid = str(panel.get("id") or "")
        if pid == "panel-scenarios":
            cur_title = "代表场景"
            for blk in panel.get("blocks") or []:
                if not isinstance(blk, dict):
                    continue
                if blk.get("type") == "prose":
                    m = re.match(r"^\*\*([^*]+)\*\*", str(blk.get("text") or "").strip())
                    if m:
                        cur_title = m.group(1).strip()
                elif blk.get("type") == "comparison":
                    rows = []
                    for r in blk.get("rows") or []:
                        if not isinstance(r, dict):
                            continue
                        cells = r.get("cells") or []
                        before = str((cells[0] if cells else {}).get("text") or "-") if isinstance(cells[0] if cells else None, dict) else str(cells[0] if cells else "-")
                        after = str((cells[1] if len(cells) > 1 else {}).get("text") or "-") if isinstance(cells[1] if len(cells) > 1 else None, dict) else str(cells[1] if len(cells) > 1 else "-")
                        rows.append({
                            "label": str(r.get("label") or "-"),
                            "before": before,
                            "after": after,
                        })
                    if rows:
                        highlights.append({"title": cur_title, "rows": rows})
    return highlights


def _extract_full_diff_rows(explainer_doc: dict) -> list[dict]:
    rows: list[dict] = []
    for panel in explainer_doc.get("panels") or []:
        if not isinstance(panel, dict) or panel.get("id") != "panel-change-details":
            continue
        for blk in panel.get("blocks") or []:
            if not isinstance(blk, dict) or blk.get("type") != "comparison":
                continue
            for r in blk.get("rows") or []:
                if not isinstance(r, dict):
                    continue
                cells = r.get("cells") or []
                act = str(cells[0].get("text") or "-") if cells and isinstance(cells[0], dict) else "-"
                detail = str(cells[1].get("text") or "-") if len(cells) > 1 and isinstance(cells[1], dict) else "-"
                rows.append({"label": str(r.get("label") or "-"), "action": act, "detail": detail})
    return rows


def _render_model_full_diff_html(
    diff_summary: dict | None,
    impact: dict | None,
    detail_rows: list[dict],
    delta_rel_name: str,
) -> str:
    has_diff = isinstance(diff_summary, dict)
    summary_label = "全量差异（7 维完整变更与影响闭包）"
    if has_diff:
        if "changed_count" in diff_summary:
            total_chg = int(diff_summary.get("changed_count", 0))
        else:
            total_chg = (
                int(diff_summary.get("total_added", 0))
                + int(diff_summary.get("total_modified", 0))
                + int(diff_summary.get("total_renamed", 0))
                + int(diff_summary.get("total_removed", 0))
            )
        summary_label = f"全量差异（7 维完整变更 · 共 {total_chg} 项）"

    inner_parts: list[str] = []
    if has_diff:
        by_dim = diff_summary.get("by_dimension") if isinstance(diff_summary.get("by_dimension"), dict) else {}
        dim_trs = []
        for dim, counts in sorted(by_dim.items()):
            if not isinstance(counts, dict):
                continue
            dim_trs.append(
                f"<tr><td>{_esc(_DIMENSION_ZH.get(dim, dim))} ({_esc(dim)})</td>"
                f"<td>{int(counts.get('added', 0))}</td>"
                f"<td>{int(counts.get('modified', 0))}</td>"
                f"<td>{int(counts.get('renamed', 0))}</td>"
                f"<td>{int(counts.get('removed', 0))}</td>"
                f"<td>{int(counts.get('unchanged', 0))}</td></tr>"
            )
        if dim_trs:
            inner_parts.append(
                '<div class="osmp-table-wrap"><table class="osmp-wb-table">'
                '<thead><tr><th>维度</th><th>新增</th><th>修改</th><th>重命名</th><th>删除</th><th>未变</th></tr></thead>'
                f'<tbody>{"".join(dim_trs)}</tbody></table></div>'
            )
        if isinstance(impact, dict):
            seeds = ", ".join(str(x) for x in (impact.get("seed_ids") or [])) or "无"
            direct = impact.get("direct_impacted_ids") or impact.get("direct_ids") or []
            trans = impact.get("transitive_impacted_ids") or impact.get("transitive_ids") or []
            stale = ", ".join(str(x) for x in (impact.get("stale_evidence_ids") or [])) or "无"
            inner_parts.append(
                f'<div class="osmp-wb-meta">影响种子：{_esc(seeds)} · 直接影响 {len(direct)} 项 · 传递影响 {len(trans)} 项 · 须复验证据：{_esc(stale)}</div>'
            )
        if detail_rows:
            d_trs = "".join(
                f"<tr><td>{_esc(r['label'])}</td><td>{_esc(r['action'])}</td><td>{_esc(r['detail'])}</td></tr>"
                for r in detail_rows
            )
            inner_parts.append(
                '<div class="osmp-table-wrap"><table class="osmp-wb-table">'
                '<thead><tr><th>维度 / 对象</th><th>动作</th><th>变更前 -&gt; 变更后</th></tr></thead>'
                f'<tbody>{d_trs}</tbody></table></div>'
            )
    else:
        inner_parts.append('<div class="osmp-wb-meta">当前未提供目标模型或增量 delta，基线与目标之间无 7 维差异可展开。</div>')

    if delta_rel_name:
        inner_parts.append(
            f'<div class="osmp-wb-meta">架构级离线差异文件：<a href="{_esc(delta_rel_name)}" tabindex="-1" aria-disabled="true" aria-hidden="true">{_esc(delta_rel_name)}</a></div>'
        )

    return (
        f'<details id="osmp-model-full-diff" class="osmp-full-diff">'
        f'<summary>{_esc(summary_label)}</summary>'
        f'<div class="osmp-collapsible-body" hidden>{"".join(inner_parts)}</div>'
        f'</details>'
    )


def _tier_count(tiers: dict, by_tier: dict, *keys: str) -> int:
    for key in keys:
        if key in tiers and tiers[key] is not None and not isinstance(tiers[key], bool):
            try:
                return int(tiers[key])
            except (TypeError, ValueError):
                pass
        if key in by_tier and by_tier[key] is not None:
            raw = by_tier[key]
            if isinstance(raw, list):
                return len(raw)
            if not isinstance(raw, bool):
                try:
                    return int(raw)
                except (TypeError, ValueError):
                    pass
    return 0


def _build_evidence_tier_badges_html(ev_summary: dict) -> str:
    tiers = ev_summary.get("tiers") if isinstance(ev_summary.get("tiers"), dict) else {}
    if not tiers and isinstance(ev_summary.get("tier_counts"), dict):
        tiers = ev_summary["tier_counts"]
    by_tier = ev_summary.get("by_tier") if isinstance(ev_summary.get("by_tier"), dict) else {}
    if not tiers and not by_tier:
        return ""

    tested_n = _tier_count(tiers, by_tier, "behavior_tested")
    symbol_n = _tier_count(tiers, by_tier, "symbol_verified")
    if "structure_only" in tiers or "structure_only" in by_tier or "file_exists_only" in tiers or "file_exists_only" in by_tier:
        structure_n = _tier_count(tiers, by_tier, "structure_only") + _tier_count(tiers, by_tier, "file_exists_only")
    else:
        source_total = _tier_count(tiers, by_tier, "source_verified")
        structure_n = max(0, source_total - symbol_n)

    if "unverified" in tiers or "unverified" in by_tier:
        unverified_n = _tier_count(tiers, by_tier, "unverified")
    else:
        unverified_n = _tier_count(tiers, by_tier, "inferred_or_declared") + _tier_count(tiers, by_tier, "missing")
        if unverified_n == 0 and ("command_declared" in tiers or "command_declared" in by_tier):
            unverified_n = _tier_count(tiers, by_tier, "command_declared")

    stale_n = _tier_count(tiers, by_tier, "stale_or_refuted", "stale_or_counter")
    return (
        '<span id="osmp-evidence-tier-badges" class="osmp-ev-tier-group" aria-label="五档证据可信度">'
        f'<span class="osmp-tier-badge osmp-tier-tested" data-evidence-tier="behavior_tested">行为实测 {tested_n}</span>'
        f'<span class="osmp-tier-badge osmp-tier-symbol" data-evidence-tier="symbol_verified">符号核验 {symbol_n}</span>'
        f'<span class="osmp-tier-badge osmp-tier-structure" data-evidence-tier="structure_only">结构在盘 {structure_n}</span>'
        f'<span class="osmp-tier-badge osmp-tier-unverified" data-evidence-tier="unverified">待核实 {unverified_n}</span>'
        f'<span class="osmp-tier-badge osmp-tier-stale" data-evidence-tier="stale_or_counter">失配/反证 {stale_n}</span>'
        '</span>'
    )


def _diff_totals_of(diff_summary: dict | None) -> tuple[int, int, int, int, int]:
    if not isinstance(diff_summary, dict):
        return 0, 0, 0, 0, 0
    added = int(diff_summary.get("total_added", 0))
    modified = int(diff_summary.get("total_modified", 0))
    renamed = int(diff_summary.get("total_renamed", 0))
    removed = int(diff_summary.get("total_removed", 0))
    if "changed_count" in diff_summary:
        total = int(diff_summary.get("changed_count", 0))
    else:
        total = added + modified + renamed + removed
    return total, added, modified, renamed, removed


def _extract_evidence_details(model: dict | None, *, drift_report: dict | None = None) -> dict[str, dict]:
    if not isinstance(model, dict):
        return {}
    drift_stale = model_projection._drift_stale_set(drift_report)
    out: dict[str, dict] = {}
    for ev in model.get("evidence") or []:
        if not isinstance(ev, dict) or not ev.get("id"):
            continue
        eid = str(ev["id"])
        eff_status, eff_kind, eff_tier = model_projection._evaluate_evidence_tier(ev, drift_stale)
        rec_raw = ev.get("execution_receipt")
        rec_out = None
        if isinstance(rec_raw, dict):
            rec_out = {
                "exit_code": rec_raw.get("exit_code"),
                "runner": str(rec_raw.get("runner") or ""),
                "output_excerpt": str(rec_raw.get("output_excerpt") or ""),
                "executed_at": str(rec_raw.get("executed_at") or ""),
                "subject_sha256": str(rec_raw.get("subject_sha256") or ""),
            }
        out[eid] = {
            "id": eid,
            "verification_kind": eff_kind,
            "status": eff_status,
            "tier": eff_tier,
            "evidence_type": str(ev.get("evidence_type") or ""),
            "path": str(ev.get("path") or ""),
            "symbol": str(ev.get("symbol") or ""),
            "content_sha256": str(ev.get("content_sha256") or ""),
            "command": str(ev.get("command") or ""),
            "execution_receipt": rec_out,
        }
    return out


def _collect_candidate_summaries(
    proj: dict,
    *,
    active_candidate_id: str,
    selected_candidate: str,
) -> list[dict]:
    summaries: list[dict] = []
    seen: set[str] = set()
    raw_list = proj.get("candidate_summaries")
    if isinstance(raw_list, list):
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            cid = str(item.get("candidate_id") or item.get("id") or "").strip()
            if not cid or cid in seen:
                continue
            seen.add(cid)
            total, added, modified, renamed, removed = _diff_totals_of(
                item.get("diff_summary") if isinstance(item.get("diff_summary"), dict) else item
            )
            summaries.append({
                "candidate_id": cid,
                "selected": bool(item.get("selected")) or (cid == selected_candidate and bool(selected_candidate)),
                "active": bool(item.get("active")) or (cid == active_candidate_id and bool(active_candidate_id)),
                "total_changed": total,
                "total_added": added,
                "total_modified": modified,
                "total_renamed": renamed,
                "total_removed": removed,
                "domains_count": int(item.get("domains_count", 0)),
                "impact_closure_count": int(item.get("impact_closure_count", 0)),
                "summary": str(item.get("summary") or item.get("description") or "-"),
                "target_revision": str(item.get("target_revision") or item.get("candidate_revision") or ""),
            })

    cand_sources = []
    if isinstance(proj.get("candidates"), dict):
        cand_sources.append(proj["candidates"])
    if isinstance(proj.get("discovery_candidates"), dict):
        cand_sources.append(proj["discovery_candidates"])
    collab_alts = (proj.get("collaboration") or {}).get("alternatives")
    if isinstance(collab_alts, dict):
        cand_sources.append(collab_alts)

    for src in cand_sources:
        for raw_cid in sorted(src.keys()):
            cid = str(raw_cid or "").strip()
            if not cid or cid in seen:
                continue
            pkg = src.get(raw_cid)
            if not isinstance(pkg, dict):
                continue
            seen.add(cid)
            diff_obj = pkg.get("diff") if isinstance(pkg.get("diff"), dict) else {}
            diff_sum = diff_obj.get("summary") if isinstance(diff_obj.get("summary"), dict) else (
                pkg.get("diff_summary") if isinstance(pkg.get("diff_summary"), dict) else None
            )
            delta_obj = pkg.get("delta") if isinstance(pkg.get("delta"), dict) else (
                pkg if "operations" in pkg else {}
            )
            ops = delta_obj.get("operations") if isinstance(delta_obj.get("operations"), list) else []
            if diff_sum is not None:
                total, added, modified, renamed, removed = _diff_totals_of(diff_sum)
            else:
                added = sum(1 for o in ops if isinstance(o, dict) and o.get("op") == "add")
                modified = sum(1 for o in ops if isinstance(o, dict) and o.get("op") == "modify")
                renamed = sum(1 for o in ops if isinstance(o, dict) and o.get("op") == "rename")
                removed = sum(1 for o in ops if isinstance(o, dict) and o.get("op") == "remove")
                total = added + modified + renamed + removed
            impact_obj = pkg.get("impact") if isinstance(pkg.get("impact"), dict) else {}
            direct = impact_obj.get("direct_impacted_ids") or impact_obj.get("direct_ids") or []
            trans = impact_obj.get("transitive_impacted_ids") or impact_obj.get("transitive_ids") or []
            changed_ids = diff_obj.get("changed_ids") or []
            closure_ids = {str(x) for x in list(direct) + list(trans) + list(changed_ids) if x}
            by_dim = diff_sum.get("by_dimension") if isinstance(diff_sum, dict) and isinstance(diff_sum.get("by_dimension"), dict) else {}
            dom_cnt = 0
            if isinstance(by_dim.get("domains"), dict):
                dom_d = by_dim["domains"]
                dom_cnt = sum(int(dom_d.get(k, 0)) for k in ("added", "modified", "renamed", "removed"))
            elif isinstance(pkg.get("model"), dict) and isinstance(pkg["model"].get("domains"), dict):
                dom_cnt = len(pkg["model"]["domains"])
            sum_txt = str(delta_obj.get("summary") or delta_obj.get("title") or pkg.get("summary") or "").strip()
            if not sum_txt and ops:
                sum_txt = f"{len(ops)} 项增量操作"
            summaries.append({
                "candidate_id": cid,
                "selected": cid == selected_candidate and bool(selected_candidate),
                "active": cid == active_candidate_id and bool(active_candidate_id),
                "total_changed": total,
                "total_added": added,
                "total_modified": modified,
                "total_renamed": renamed,
                "total_removed": removed,
                "domains_count": dom_cnt,
                "impact_closure_count": len(closure_ids) if closure_ids else len(ops),
                "summary": sum_txt or "-",
                "target_revision": str(pkg.get("candidate_revision") or pkg.get("target_revision") or ""),
            })
    return summaries


def _render_candidate_section_html(cand_list: list[dict], mode: str, active_cid: str) -> str:
    if not cand_list:
        return ""
    mode_q = _url_quote(mode, safe="")
    links = []
    opts = []
    rows = []
    for cand in cand_list:
        cid = cand["candidate_id"]
        cid_q = _url_quote(cid, safe="")
        href = f"?candidate={cid_q}&mode={mode_q}"
        is_active = bool(cand.get("active")) or (cid == active_cid and bool(active_cid))
        is_selected = bool(cand.get("selected"))
        cls = "osmp-wb-link is-active" if is_active else "osmp-wb-link"
        cur_attr = ' aria-current="page"' if is_active else ""
        tags = []
        if is_active:
            tags.append("当前查看")
        if is_selected:
            tags.append("已选定")
        tag_str = f"（{' / '.join(tags)}）" if tags else ""
        links.append(f'<a class="{cls}" href="{_esc(href)}"{cur_attr}>{_esc(cid)}{_esc(tag_str)}</a>')
        opts.append(
            f'<option value="{_esc(cid)}"{" selected" if is_active else ""}>{_esc(cid)}{_esc(tag_str)}</option>'
        )
        stat_badges = []
        if is_active:
            stat_badges.append('<span class="osmp-wb-badge osmp-tier-symbol">当前</span>')
        if is_selected:
            stat_badges.append('<span class="osmp-wb-badge osmp-wb-ok">已选定</span>')
        if not stat_badges:
            stat_badges.append('<span class="osmp-wb-badge">候选</span>')
        scale = f"+{cand['total_added']} / ~{cand['total_modified']} / ⇄{cand['total_renamed']} / -{cand['total_removed']}"
        rows.append(
            f'<tr data-candidate-row="{_esc(cid)}">'
            f'<td><strong>{_esc(cid)}</strong></td>'
            f'<td>{" ".join(stat_badges)}</td>'
            f'<td>{_esc(scale)}（共 {int(cand["total_changed"])} 项）</td>'
            f'<td>域 {int(cand["domains_count"])} · 闭包 {int(cand["impact_closure_count"])}</td>'
            f'<td>{_esc(cand["summary"])}</td>'
            f'<td><button type="button" class="osmp-wb-btn" data-osmp-select-candidate="{_esc(cid)}">选定此候选方案</button></td>'
            '</tr>'
        )
    matrix_open = ""
    return (
        '<div id="osmp-candidate-bar" class="osmp-wb-card">'
        '<div class="osmp-cand-switcher" role="navigation" aria-label="候选方案切换">'
        '<strong>候选方案：</strong>'
        f'{"".join(links)}'
        f'<select id="osmp-candidate-select" class="osmp-wb-select" aria-label="下拉切换候选方案" style="width:auto;max-width:260px;">{"".join(opts)}</select>'
        '</div>'
        f'<details id="osmp-candidate-matrix" class="osmp-wb-drawer" style="margin-top:8px;padding:8px 12px;"{matrix_open}>'
        f'<summary>多候选对比摘要表（共 {len(cand_list)} 个候选）</summary>'
        '<div class="osmp-table-wrap"><table class="osmp-wb-table">'
        '<thead><tr><th>候选 ID</th><th>状态</th><th>变更规模</th><th>域 / 影响闭包</th><th>核心方案差异</th><th>操作</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
        '</details>'
        '</div>'
    )


def _render_tradeoff_cards_html(proj: dict) -> str:
    collab = proj.get("collaboration") if isinstance(proj.get("collaboration"), dict) else {}
    tradeoffs = [
        td for td in (collab.get("tradeoffs") or [])
        if isinstance(td, dict) and str(td.get("status") or "open") != "resolved"
    ]
    if not tradeoffs:
        return ""
    cards = []
    for idx, td in enumerate(tradeoffs):
        td_id = str(td.get("tradeoff_id") or td.get("id") or f"td-{idx + 1}")
        title = str(td.get("title") or td_id)
        background = str(td.get("background") or "")
        recommendation = str(td.get("recommendation") or "")
        target_ids = td.get("target_ids") or []
        target_id = str(target_ids[0]) if target_ids else td_id
        options = td.get("options") or []
        opt_parts = []
        for o_idx, opt in enumerate(options):
            if isinstance(opt, dict):
                opt_val = str(opt.get("id") or opt.get("value") or opt.get("label") or f"opt-{o_idx + 1}")
                opt_lbl = str(opt.get("label") or opt.get("name") or opt_val)
                extra_bits = []
                if opt.get("pros"):
                    extra_bits.append(f"利：{opt['pros']}")
                if opt.get("cons"):
                    extra_bits.append(f"弊：{opt['cons']}")
                if not extra_bits and (opt.get("summary") or opt.get("description")):
                    extra_bits.append(str(opt.get("summary") or opt.get("description")))
                extra_html = f'<span class="osmp-wb-meta">{" · ".join(_esc(x) for x in extra_bits)}</span>' if extra_bits else ""
            else:
                opt_val = str(opt)
                opt_lbl = opt_val
                extra_html = ""
            opt_parts.append(
                f'<label class="osmp-option-pill">'
                f'<span><input type="radio" name="tradeoff-{_esc(td_id)}" value="{_esc(opt_val)}"> {_esc(opt_lbl)}</span>'
                f'{extra_html}</label>'
            )
        rec_html = f'<div class="osmp-wb-meta">建议倾向：{_esc(recommendation)}</div>' if recommendation else ""
        bg_html = f'<p>{_esc(background)}</p>' if background else ""
        cards.append(
            f'<div class="osmp-tradeoff-card" data-tradeoff-id="{_esc(td_id)}" data-tradeoff-target="{_esc(target_id)}">'
            f'<h4>[{_esc(td_id)}] {_esc(title)}</h4>'
            f'{bg_html}{rec_html}'
            f'<div class="osmp-tradeoff-options">{"".join(opt_parts)}</div>'
            '<label class="osmp-wb-label">拍板决策原话</label>'
            f'<textarea class="osmp-wb-textarea" rows="2" data-tradeoff-quote="{_esc(td_id)}" placeholder="填写本次取舍拍板的决策理由原话"></textarea>'
            '<div class="osmp-wb-row" style="margin-top:8px;margin-bottom:0;">'
            f'<button type="button" class="osmp-wb-primary" data-osmp-resolve-tradeoff="{_esc(td_id)}">确认拍板</button>'
            '</div></div>'
        )
    return (
        '<section id="osmp-tradeoff-cards" class="osmp-wb-card" aria-label="待拍板取舍">'
        f'<h3>待拍板方案取舍（{len(tradeoffs)} 项）</h3>'
        f'{"".join(cards)}'
        '</section>'
    )


def _render_evidence_drawer_html(proj: dict, objects: dict) -> str:
    ev_details = proj.get("evidence_details") if isinstance(proj.get("evidence_details"), dict) else {}
    entries_html: list[str] = []
    shown_ev_ids: set[str] = set()

    def _ev_card_html(owner_id: str, owner_label: str, eid: str, info: dict) -> str:
        vk = str(info.get("verification_kind") or "")
        vk_zh = _VERIFICATION_KIND_ZH.get(vk, vk or "待核实")
        path_txt = str(info.get("path") or "")
        sym_txt = str(info.get("symbol") or "")
        anchor = f"{path_txt}#{sym_txt}" if (path_txt and sym_txt) else (path_txt or sym_txt or "-")
        sha_full = str(info.get("content_sha256") or "")
        sha_short = sha_full[:12] if sha_full else "-"
        rec = info.get("execution_receipt") if isinstance(info.get("execution_receipt"), dict) else None
        rec_html = ""
        if rec is not None:
            ec = rec.get("exit_code")
            runner = str(rec.get("runner") or "-")
            excerpt = str(rec.get("output_excerpt") or "")
            excerpt_html = f'<pre class="osmp-wb-code">{_esc(excerpt)}</pre>' if excerpt else ""
            rec_html = (
                f'<div class="osmp-wb-meta">执行回执：exit_code=<code>{_esc(ec)}</code> · '
                f'runner=<code>{_esc(runner)}</code></div>{excerpt_html}'
            )
        tier = str(info.get("tier") or "")
        tier_cls = (
            "osmp-tier-tested" if (tier == "behavior_tested" or (not tier and vk == "behavior_tested"))
            else "osmp-tier-symbol" if vk == "symbol_verified"
            else "osmp-tier-structure" if vk in ("file_exists", "structure_checked")
            else "osmp-tier-stale" if (tier == "stale_or_refuted" or vk in ("counter_example", "stale_hash", "symbol_missing"))
            else "osmp-tier-unverified"
        )
        vk_tag = f" ({_esc(vk)})" if vk else ""
        return (
            f'<div class="osmp-ev-item" data-ev-owner="{_esc(owner_id)}" data-ev-id="{_esc(eid)}">'
            f'<div class="osmp-wb-row" style="margin-bottom:4px;">'
            f'<strong>{_esc(owner_label)}</strong><span> → </span><code>{_esc(eid)}</code>'
            f'<span class="osmp-tier-badge {tier_cls}">{_esc(vk_zh)}{vk_tag}</span>'
            '</div>'
            f'<div class="osmp-wb-meta">源码锚点：<code>{_esc(anchor)}</code> · '
            f'content_sha256：<code title="{_esc(sha_full)}">{_esc(sha_short)}</code></div>'
            f'{rec_html}'
            '</div>'
        )

    for oid in sorted(objects.keys()):
        obj = objects[oid]
        if not isinstance(obj, dict):
            continue
        trace_evs = ((obj.get("trace") or {}).get("evidence") or []) if isinstance(obj.get("trace"), dict) else []
        for eid in trace_evs:
            eid_str = str(eid)
            info = ev_details.get(eid_str)
            if not info and eid_str in objects and objects[eid_str].get("kind") == "evidence":
                eobj = objects[eid_str]
                info = {
                    "id": eid_str,
                    "verification_kind": str(eobj.get("verification_kind") or ""),
                    "path": str(eobj.get("path") or ""),
                    "symbol": str(eobj.get("symbol") or ""),
                    "content_sha256": str(eobj.get("content_sha256") or ""),
                    "execution_receipt": eobj.get("execution_receipt"),
                }
            if isinstance(info, dict):
                shown_ev_ids.add(eid_str)
                entries_html.append(_ev_card_html(oid, f"{obj.get('name', oid)} [{oid}]", eid_str, info))

    for eid in sorted(ev_details.keys()):
        if eid in shown_ev_ids:
            continue
        entries_html.append(_ev_card_html(eid, f"证据条目 [{eid}]", eid, ev_details[eid]))

    if not entries_html:
        return ""
    return (
        '<details id="osmp-evidence-drawer" class="osmp-wb-drawer">'
        f'<summary>两跳证据链抽屉（共 {len(entries_html)} 条对象与证据关联，按需展开）</summary>'
        f'{"".join(entries_html)}'
        '</details>'
    )


def _render_discovery_summary(proj: dict, objects: dict, *, active_candidate_id: str = "", mode: str = "project") -> str:
    state = proj.get("collaboration") if isinstance(proj.get("collaboration"), dict) else {}
    derived = proj.get("discovery") if isinstance(proj.get("discovery"), dict) else {}
    findings = proj.get("drift_findings") or []
    blocking_findings = proj.get("blocking_findings") or ((proj.get("drift_report") or {}).get("blocking_findings") if isinstance(proj.get("drift_report"), dict) else None) or []
    background_findings = proj.get("background_findings") or ((proj.get("drift_report") or {}).get("background_findings") if isinstance(proj.get("drift_report"), dict) else None) or []
    feedback_items = [e for e in (state.get("review_feedback") or []) if isinstance(e, dict)]
    if not state and not derived and not findings and not blocking_findings and not background_findings and mode == "project":
        return ""
    state_code = str(derived.get("state") or "")
    title, guidance = _MODEL_STATE_META.get(state_code, ("协作记录与研究台账", "按需核对研究结论、原话贡献与反馈结案状态。"))
    tasks = [t for t in (state.get("research") or []) if isinstance(t, dict)]
    contributions = [c for c in (state.get("contributions") or []) if isinstance(c, dict)]

    parts = [
        '<details id="osmp-discovery" class="osmp-wb-drawer">',
        f'<summary>协作记录与研究台账 · {_esc(title)}（{len(contributions)} 条原话 · {len(tasks)} 项研究 · {len(feedback_items)} 条反馈）</summary>',
        f'<div class="osmp-wb-meta">{_esc(guidance)} · 第 {int(state.get("round", 1))} 轮 · '
        f'{len(derived.get("pending_research_merges") or [])} 项待合入</div>',
    ]
    if blocking_findings or background_findings:
        parts.append(
            f'<div class="osmp-wb-meta">漂移分流：阻塞性漂移 {len(blocking_findings)} 项 · 背景漂移 {len(background_findings)} 项</div>'
        )
        for label, group in (("阻塞性漂移", blocking_findings), ("背景漂移", background_findings)):
            if not group:
                continue
            parts.append(f'<h4>{_esc(label)}（{len(group)} 项）</h4>')
            for finding in group:
                if not isinstance(finding, dict):
                    continue
                oid = str(finding.get("object_id") or "")
                chip = f'<button type="button" class="osmp-wb-chip" data-osmp-focus="{_esc(oid)}">{_esc(oid)}</button>' if oid in objects else ""
                parts.append(f'<p>{chip} {_esc(finding.get("detail") or finding.get("code") or "")}</p>')
    elif findings:
        parts.append(f'<h4>代码与基线差异（{len(findings)} 处）</h4>')
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            oid = str(finding.get("object_id") or "")
            chip = f'<button type="button" class="osmp-wb-chip" data-osmp-focus="{_esc(oid)}">{_esc(oid)}</button>' if oid in objects else ""
            parts.append(f'<p>{chip} {_esc(finding.get("detail", ""))}</p>')

    for action in derived.get("next_actions") or []:
        if isinstance(action, dict) and action.get("action") == "investigate_question":
            parts.append(f'<p>待核查问题：{_esc(action.get("question", ""))}</p>')
    for item in derived.get("blocking_questions") or []:
        if isinstance(item, dict):
            parts.append(f'<p>待拍板：{_esc(item.get("title", ""))}</p>')
    for item in derived.get("conflicts") or []:
        if isinstance(item, dict):
            parts.append(f'<p>冲突：{_esc(item.get("object_id", ""))} · {_esc(item.get("detail") or item.get("code", ""))}</p>')
    for item in derived.get("stale_confirmations") or []:
        if isinstance(item, dict):
            parts.append(f'<p>待重新确认 · {_esc(item.get("target_id", ""))}</p>')
    for item in derived.get("challenged_hypotheses") or []:
        if isinstance(item, dict):
            parts.append(f'<p>存反证假设 · {_esc(item.get("contribution_id") or item.get("raw_quote") or "")}</p>')

    for task in sorted(tasks, key=lambda t: not t.get("pending_merge")):
        status = {
            "registered": "待研究",
            "in_progress": "研究中",
            "collected": "待合入",
            "merged": "已合入",
            "terminated": "已终止",
        }.get(task.get("status"), "待核对")
        if task.get("budget_exceeded") and task.get("status") == "in_progress":
            status = "已超预算，请回收已有发现或终止"
        if task.get("late_arrival") or task.get("arrived_late"):
            status = "迟到结果 · " + status
        parts.append(f'<h4>{_esc(status)} · {_esc(task.get("topic", "研究任务"))}</h4>')
        parts.append(f'<p>{_esc(task.get("question", ""))}</p>')
        budget = task.get("budget") or {}
        if isinstance(budget, dict) and budget:
            parts.append(
                f'<div class="osmp-wb-meta">{_esc(task.get("research_id", ""))} · {_esc(task.get("owner", ""))} · '
                f'步骤 {budget.get("spent_steps", 0)}/{budget.get("max_steps", 0)} · '
                f'用时 {budget.get("spent_seconds", 0):g}/{budget.get("max_seconds", 0):g} 秒</div>'
            )
        for oid in task.get("target_ids") or []:
            if oid in objects:
                parts.append(f'<button type="button" class="osmp-wb-chip" data-osmp-focus="{_esc(oid)}">{_esc(objects[oid]["name"])} · {_esc(oid)}</button>')
        if task.get("counter_hypothesis"):
            parts.append(f'<p><strong>反向假设</strong>　{_esc(task["counter_hypothesis"])}</p>')
        for entry in task.get("counter_evidence") or []:
            if isinstance(entry, dict):
                label = "反证" if entry.get("refutes_hypothesis", True) else "补充证据"
                parts.append(f'<p><strong>{label}</strong>　{_esc(entry.get("claim", ""))} · {_esc(str(entry.get("evidence", "")))}</p>')
            else:
                parts.append(f'<p><strong>反证</strong>　{_esc(str(entry))}</p>')
        if task.get("findings"):
            parts.append('<p><strong>发现</strong>　' + " · ".join(_esc(str(x)) for x in task["findings"]) + "</p>")
        if task.get("evidence_refs"):
            parts.append('<p><strong>证据来源</strong>　' + " · ".join(_esc(str(x)) for x in task["evidence_refs"]) + "</p>")
        if isinstance(task.get("termination_record"), dict):
            parts.append(f'<p>终止原因　{_esc(task["termination_record"].get("reason", ""))}</p>')
        if task.get("conclusion"):
            parts.append(f'<p><strong>结论</strong>　{_esc(task["conclusion"])}</p>')
        merge = task.get("merge_record") if isinstance(task.get("merge_record"), dict) else {}
        if merge:
            parts.append(f'<p>合入决定　{_esc(merge.get("resolution", ""))} · {_esc(merge.get("note", ""))}</p>')

    if contributions:
        parts.append('<h4>原话与假设记录（完整保留，未经截断）</h4>')
        for entry in reversed(contributions):
            tag = "已取代" if entry.get("status") == "superseded" else ("有反证" if entry.get("challenged_by_counter_evidence") else "")
            parts.append(
                f'<div class="osmp-fb-item">'
                f'<div class="osmp-wb-meta"><strong>{_esc(entry.get("contributor", ""))}</strong> · {_esc(entry.get("kind", ""))} {_esc(tag)}</div>'
                f'<div class="osmp-quote-raw">{_esc(entry.get("raw_quote", ""))}</div>'
                '</div>'
            )

    if feedback_items:
        active_cid_norm = active_candidate_id.strip()
        cur_fb = [
            fb for fb in feedback_items
            if (not str(fb.get("review_candidate_id") or "").strip())
            or str(fb.get("review_candidate_id") or "").strip() == active_cid_norm
        ]
        other_fb = [
            fb for fb in feedback_items
            if str(fb.get("review_candidate_id") or "").strip()
            and str(fb.get("review_candidate_id") or "").strip() != active_cid_norm
        ]
        parts.append(f'<div id="osmp-collab-feedback-history" data-active-candidate="{_esc(active_candidate_id)}">')
        parts.append(f'<h4>当前候选反馈历史（候选：{_esc(active_candidate_id or "基线")} · {len(cur_fb)} 条）</h4>')
        for fb in reversed(cur_fb):
            fb_cid = str(fb.get("review_candidate_id") or "").strip()
            st_raw = str(fb.get("resolution_status") or fb.get("lifecycle_status") or "open")
            st_zh = _FEEDBACK_STATUS_LABELS.get(st_raw, st_raw)
            res_note = str(fb.get("resolution_note") or "").strip()
            note_html = f'<div class="osmp-wb-meta">结案说明：{_esc(res_note)}</div>' if res_note else ""
            scope_badge = '<span class="osmp-wb-badge">全局</span> ' if (active_cid_norm and not fb_cid) else ""
            parts.append(
                f'<div class="osmp-fb-item" data-fb-candidate="{_esc(fb_cid)}" data-fb-status="{_esc(st_raw)}">'
                f'<span class="osmp-wb-badge osmp-fb-status-{_esc(st_raw)}">{_esc(st_zh)}</span> '
                f'{scope_badge}'
                f'<span class="osmp-wb-meta">[{_esc(fb.get("action", ""))}] {_esc(fb.get("object_id", ""))} ({_esc(fb.get("contributor", ""))})</span>'
                f'<div class="osmp-quote-raw">{_esc(fb.get("raw_quote", ""))}</div>'
                f'{note_html}'
                '</div>'
            )
        if not cur_fb:
            parts.append('<div class="osmp-wb-meta">当前候选暂无反馈记录。</div>')
        if other_fb:
            parts.append(
                f'<details class="osmp-other-cand-feedback" style="margin-top:8px;">'
                f'<summary>其他候选反馈（已隔离，共 {len(other_fb)} 条）</summary>'
            )
            for fb in reversed(other_fb):
                st_raw = str(fb.get("resolution_status") or fb.get("lifecycle_status") or "open")
                st_zh = _FEEDBACK_STATUS_LABELS.get(st_raw, st_raw)
                cand_owner = str(fb.get("review_candidate_id") or "基线")
                res_note = str(fb.get("resolution_note") or "").strip()
                note_html = f'<div class="osmp-wb-meta">结案说明：{_esc(res_note)}</div>' if res_note else ""
                parts.append(
                    f'<div class="osmp-fb-item" data-fb-candidate="{_esc(str(fb.get("review_candidate_id") or ""))}" data-fb-status="{_esc(st_raw)}">'
                    f'<span class="osmp-wb-badge osmp-fb-status-{_esc(st_raw)}">{_esc(st_zh)}</span> '
                    f'<span class="osmp-wb-badge">候选: {_esc(cand_owner)}</span> '
                    f'<span class="osmp-wb-meta">[{_esc(fb.get("action", ""))}] {_esc(fb.get("object_id", ""))} ({_esc(fb.get("contributor", ""))})</span>'
                    f'<div class="osmp-quote-raw">{_esc(fb.get("raw_quote", ""))}</div>'
                    f'{note_html}'
                    '</div>'
                )
            parts.append('</details>')
        parts.append('</div>')

    parts.append('</details>')
    return "".join(parts)


def _inject_model_workbench(
    raw_explainer_html: str,
    proj: dict,
    *,
    mode: str,
    root_path: Path | None,
    delta_html: str = "",
    delta_rel_name: str = "",
    focus_id: str | None = None,
) -> str:
    explainer_doc = proj.get("explainer_doc") if isinstance(proj.get("explainer_doc"), dict) else {}
    navigation = proj.get("navigation") if isinstance(proj.get("navigation"), dict) else {}
    compact_nav = _compact_navigation_for_embed(navigation)
    objects = compact_nav["objects"]
    object_hashes = _compute_object_content_hashes(navigation)
    ev_summary = proj.get("evidence_summary") if isinstance(proj.get("evidence_summary"), dict) else {}
    model_rev = str(proj.get("model_revision") or "")
    target_rev = str(proj.get("target_revision") or "")
    baseline_state = str(proj.get("baseline_state") or "unknown")
    unknown_scopes = proj.get("unknown_scopes") if isinstance(proj.get("unknown_scopes"), list) else []
    diff_summary = proj.get("diff_summary") if isinstance(proj.get("diff_summary"), dict) else None
    impact = proj.get("impact") if isinstance(proj.get("impact"), dict) else None
    collab = proj.get("collaboration") if isinstance(proj.get("collaboration"), dict) else {}
    derived = proj.get("discovery") if isinstance(proj.get("discovery"), dict) else {}
    mode_zh = MODEL_VIEW_MODE_LABELS.get(mode, mode)
    root_str = str(root_path) if root_path is not None else ""
    active_cid = str(proj.get("candidate_id") or proj.get("review_candidate_id") or "").strip()
    selected_cand = str(collab.get("selected_candidate") or "").strip()
    change_id = str(proj.get("change_id") or (Path(proj["change_dir"]).name if proj.get("change_dir") else "") or (root_path.name if root_path is not None else "project"))

    ordered_ids = sorted(
        objects.keys(),
        key=lambda oid: (_MODEL_WORKBENCH_KIND_PRIORITY.get(objects[oid]["kind"], 99), oid),
    )
    initial_focus = focus_id if (focus_id and focus_id in objects) else (ordered_ids[0] if ordered_ids else "")

    ev_counts = ev_summary.get("counts", {})
    ev_text = (
        f"实测 {int(ev_counts.get('verified', 0))} · "
        f"推演 {int(ev_counts.get('inferred', 0))} · "
        f"缺证据 {int(ev_counts.get('missing', 0))} · "
        f"过期 {int(ev_counts.get('stale', 0))}"
    )
    ev_tier_html = _build_evidence_tier_badges_html(ev_summary)
    rev_text = f"rev: {model_rev[:12] or 'unknown'}" + (f" → {target_rev[:12]}" if target_rev and target_rev != model_rev else "")

    state_code = str(derived.get("state") or "")
    state_pill = ""
    if state_code:
        st_label, st_guide = _MODEL_STATE_META.get(state_code, (state_code, ""))
        state_pill = (
            f'<span id="osmp-model-state-pill" class="osmp-wb-badge osmp-wb-state-{_esc(state_code)}" '
            f'data-state="{_esc(state_code)}" title="{_esc(st_guide)}">{_esc(st_label)} ({_esc(state_code)})</span>'
        )

    blocker_badges: list[str] = []
    open_tradeoffs = [
        td for td in (collab.get("tradeoffs") or [])
        if isinstance(td, dict) and str(td.get("status") or "open") != "resolved"
    ]
    if open_tradeoffs:
        blocker_badges.append(f'<span class="osmp-wb-badge osmp-wb-warn">待拍板 {len(open_tradeoffs)}</span>')
    dr = proj.get("drift_report") if isinstance(proj.get("drift_report"), dict) else {}
    blk_find = proj.get("blocking_findings") if isinstance(proj.get("blocking_findings"), list) else (dr.get("blocking_findings") or [])
    bg_find = proj.get("background_findings") if isinstance(proj.get("background_findings"), list) else (dr.get("background_findings") or [])
    if blk_find or bg_find:
        if blk_find:
            blocker_badges.append(f'<span class="osmp-wb-badge osmp-wb-warn">阻塞漂移 {len(blk_find)}</span>')
        if bg_find:
            blocker_badges.append(f'<span class="osmp-wb-badge">背景漂移 {len(bg_find)}</span>')
    stale_confs = derived.get("stale_confirmations") or []
    if stale_confs:
        blocker_badges.append(f'<span class="osmp-wb-badge osmp-wb-warn">过期确认 {len(stale_confs)}</span>')
    if unknown_scopes:
        blocker_badges.append(f'<span class="osmp-wb-badge osmp-wb-warn">未知范围 {len(unknown_scopes)}</span>')

    diff_badge = ""
    if diff_summary is not None:
        total_chg, added, modified, renamed, removed = _diff_totals_of(diff_summary)
        diff_badge = (
            f'<span id="osmp-model-diff-summary" class="osmp-wb-badge">'
            f'+{added} / ~{modified} / ⇄{renamed} / -{removed}（共 {total_chg} 项）'
            '</span>'
        )

    mode_links = []
    for m_key in ("project", "co_creation", "change_review"):
        m_lbl = MODEL_VIEW_MODE_LABELS.get(m_key, m_key)
        query = f"?mode={_url_quote(m_key, safe='')}&candidate={_url_quote(active_cid, safe='')}" if active_cid else f"?mode={_url_quote(m_key, safe='')}"
        is_cur = m_key == mode
        cls = "osmp-wb-link is-active" if is_cur else "osmp-wb-link"
        cur_attr = ' aria-current="page"' if is_cur else ""
        mode_links.append(f'<a class="{cls}" href="{_esc(query)}"{cur_attr}>{_esc(m_lbl)}</a>')

    plan_link_html = ""
    if proj.get("has_plan_view") or proj.get("plan_view_url"):
        plan_href = str(proj.get("plan_view_url") or "/plan")
        plan_link_html = (
            f'<a id="osmp-plan-link" class="osmp-wb-link" href="{_esc(plan_href)}" '
            'title="切换至 Stage-A 计划签核视图（离线可打开 LOGICAL_PLAN.html）">计划签核视图</a>'
        )

    delta_btn = (
        '<button type="button" id="osmp-open-delta" class="osmp-bar-btn">架构 Delta</button>'
        if delta_html
        else ""
    )

    top_bar = (
        f'<div id="osmp-model-bar" role="region" aria-label="OSMP Executive Decision Strip">'
        f'<span id="osmp-model-mode-badge" class="osmp-wb-badge osmp-wb-mode-{_esc(mode)}">{_esc(mode_zh)} ({_esc(mode)})</span>'
        f'<nav class="osmp-wb-modes" aria-label="审阅模式切换">{"".join(mode_links)}{plan_link_html}</nav>'
        f'{state_pill}'
        f'<span id="osmp-model-rev-pill" class="osmp-wb-badge">{_esc(rev_text)}</span>'
        f'<span class="osmp-wb-badge">基线: {_esc(baseline_state)}</span>'
        f'{"".join(blocker_badges)}'
        f'{diff_badge}'
        f'<span id="osmp-model-ev-summary" class="osmp-wb-ev">{_esc(ev_text)}</span>'
        f'{ev_tier_html}'
        f'<div class="osmp-wb-actions">'
        f'{delta_btn}'
        f'<button type="button" id="osmp-toggle-offline" class="osmp-bar-btn">离线命令</button>'
        f'<button type="button" id="osmp-toggle-dock" class="osmp-bar-btn" aria-expanded="false" aria-controls="osmp-feedback-panel">批注与决策</button>'
        f'</div>'
        f'</div>'
        f'<div id="osmp-stale-banner" hidden></div>'
        f'<div id="osmp-cmd-receipt" hidden>命令回执：<code></code></div>'
    )

    cand_summaries = _collect_candidate_summaries(
        proj,
        active_candidate_id=active_cid,
        selected_candidate=selected_cand,
    )
    bridge_parts = [
        _render_tradeoff_cards_html(proj),
        _render_candidate_section_html(cand_summaries, mode, active_cid),
        _render_discovery_summary(proj, objects, active_candidate_id=active_cid, mode=mode),
        _render_evidence_drawer_html(proj, objects),
    ]
    bridge_inner = "".join(p for p in bridge_parts if p)
    bridge_html = (
        f'<div id="osmp-workbench-bridge" aria-label="OSMP 审阅桥接与按需抽屉">{bridge_inner}</div>'
        if bridge_inner
        else ""
    )

    select_opts = "".join(
        f'<option value="{_esc(oid)}"{" selected" if oid == initial_focus else ""}>'
        f'{_esc(objects[oid]["kind"])} · {_esc(objects[oid]["name"])} [{_esc(oid)}]</option>'
        for oid in ordered_ids
    )
    action_opts = "".join(
        f'<option value="{_esc(act)}">{_esc(MODEL_FEEDBACK_ACTION_LABELS[act])} ({_esc(act)})</option>'
        for act in MODEL_FEEDBACK_ACTIONS
    )
    action_dock = (
        '<aside id="osmp-action-dock" aria-label="原位批注与决策动作坞">'
        '<div id="osmp-feedback-panel" hidden>'
        '<div class="osmp-wb-row" style="justify-content:space-between;margin-bottom:6px;">'
        '<h3 style="margin:0;">原位批注与决策回流</h3>'
        '<button type="button" id="osmp-dock-close" class="osmp-bar-btn">收起</button>'
        '</div>'
        '<div id="osmp-fb-target" class="osmp-wb-meta"></div>'
        '<label class="osmp-wb-label" for="osmp-object-select">目标对象</label>'
        f'<select id="osmp-object-select" class="osmp-wb-select">{select_opts}</select>'
        '<label class="osmp-wb-label" for="osmp-fb-action">法定回流动作</label>'
        f'<select id="osmp-fb-action" class="osmp-wb-select">{action_opts}</select>'
        '<div id="osmp-fb-tradeoff-fields" hidden>'
        '<label class="osmp-wb-label" for="osmp-fb-tradeoff-id">取舍 ID（tradeoff_id）</label>'
        '<input id="osmp-fb-tradeoff-id" class="osmp-wb-input" type="text" placeholder="取舍 ID（tradeoff_id）">'
        '<label class="osmp-wb-label" for="osmp-fb-chosen-option">选定选项 / 候选 ID（chosen_option）</label>'
        '<input id="osmp-fb-chosen-option" class="osmp-wb-input" type="text" placeholder="输入所选选项或候选 ID">'
        '</div>'
        '<label class="osmp-wb-label" for="osmp-fb-contributor">贡献者</label>'
        '<input id="osmp-fb-contributor" class="osmp-wb-input" type="text" placeholder="输入姓名或标识">'
        '<label class="osmp-wb-label" for="osmp-fb-quote">决策原话 / 意见说明（按四维键本地保存草稿）</label>'
        '<textarea id="osmp-fb-quote" class="osmp-wb-textarea" rows="3" placeholder="绑定当前对象、候选与基线修订；过期提交将被服务端 409 拒绝"></textarea>'
        '<div class="osmp-wb-row" style="margin-top:8px;margin-bottom:0;">'
        '<button type="button" id="osmp-fb-submit" class="osmp-wb-primary">复制反馈草稿</button>'
        '</div>'
        '<div id="osmp-fb-result" class="osmp-wb-result" hidden></div>'
        '<code id="osmp-fb-cmd-preview" class="osmp-wb-code"></code>'
        '<div class="osmp-wb-row" style="margin-top:10px;margin-bottom:4px;">'
        '<label class="osmp-wb-meta" style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;">'
        '<input type="checkbox" id="osmp-show-all-cand-feedback">显示其他候选反馈'
        '</label></div>'
        '<div id="osmp-fb-history"></div>'
        '</div>'
        '<button type="button" id="osmp-dock-toggle" class="osmp-wb-primary" aria-expanded="false" aria-controls="osmp-feedback-panel">批注与决策</button>'
        '</aside>'
    )

    detail_rows = _extract_full_diff_rows(explainer_doc)
    full_diff_html = _render_model_full_diff_html(diff_summary, impact, detail_rows, delta_rel_name)

    review_args = ["bash", str(Path(__file__).resolve().with_name("validate.sh")), "osmp", "model", "review"]
    if proj.get("change_dir"):
        review_args.append(proj["change_dir"])
    review_args.extend(["--root", root_str or "<project-root>", "--mode", mode])
    if active_cid:
        review_args.extend(["--candidate", active_cid])
    offline_cmd = shlex.join(review_args)
    offline_tools = (
        f'<details id="osmp-offline-tools" class="osmp-legend-bar">'
        f'<summary>离线可读说明与 CLI 复现命令（展开后可使用复制按钮）</summary>'
        f'<div class="osmp-legend-inner" hidden>'
        f'<div class="osmp-legend-bar-row">'
        f'<span>模式：{_esc(mode_zh)}</span>'
        f'<span>基线修订：{_esc(model_rev[:12] or "unknown")}</span>'
        f'<button type="button" id="osmp-copy-cmd" class="osmp-bar-btn" disabled tabindex="-1" aria-hidden="true">复制审阅命令</button>'
        f'</div>'
        f'<code id="osmp-sign-cmd-preview">{_esc(offline_cmd)}</code>'
        f'</div>'
        f'</details>'
    )

    feedback_embed = []
    for entry in (collab.get("review_feedback") or []):
        if not isinstance(entry, dict):
            continue
        res_status = str(entry.get("resolution_status") or entry.get("lifecycle_status") or "open")
        feedback_embed.append({
            "action": str(entry.get("action") or ""),
            "object_id": str(entry.get("object_id") or ""),
            "contributor": str(entry.get("contributor") or ""),
            "raw_quote": str(entry.get("raw_quote") or ""),
            "review_candidate_id": str(entry.get("review_candidate_id") or ""),
            "lifecycle_status": str(entry.get("lifecycle_status") or res_status),
            "resolution_status": res_status,
            "resolution_note": str(entry.get("resolution_note") or ""),
        })

    embed_data = {
        "mode": mode,
        "change_id": change_id,
        "model_revision": model_rev,
        "target_revision": target_rev,
        "baseline_state": baseline_state,
        "root": root_str,
        "initial_focus_id": initial_focus,
        "change_dir": proj.get("change_dir", ""),
        "review_candidate_id": active_cid,
        "selected_candidate": selected_cand,
        "candidates": cand_summaries,
        "evidence_details": proj.get("evidence_details") if isinstance(proj.get("evidence_details"), dict) else {},
        "feedback": feedback_embed,
        "evidence_summary": ev_summary,
        "diff_summary": diff_summary,
        "object_hashes": object_hashes,
        "navigation": compact_nav,
    }

    delta_dialog = ""
    if delta_html:
        gz_b64 = base64.b64encode(gzip.compress(delta_html.encode("utf-8"), 9, mtime=0)).decode("ascii")
        delta_dialog = (
            '<dialog id="osmp-delta-dialog" aria-label="Architecture Delta">'
            '<header><span>架构差异视图 Architecture Delta</span>'
            '<button type="button" id="osmp-close-delta" class="osmp-bar-btn">关闭</button></header>'
            '<iframe id="osmp-delta-frame" title="Architecture Delta"></iframe>'
            f'<script type="application/octet-stream" id="osmp-delta-gz">{gz_b64}</script>'
            '</dialog>'
        )

    out_html = raw_explainer_html
    if "</head>" in out_html:
        out_html = out_html.replace("</head>", f"{_MODEL_WORKBENCH_CSS}\n</head>", 1)
    elif "</HEAD>" in out_html:
        out_html = out_html.replace("</HEAD>", f"{_MODEL_WORKBENCH_CSS}\n</HEAD>", 1)
    else:
        out_html = _MODEL_WORKBENCH_CSS + "\n" + out_html

    body_match = re.search(r"<body\b[^>]*>", out_html, re.IGNORECASE)
    if body_match:
        ins = body_match.end()
        out_html = out_html[:ins] + "\n" + top_bar + "\n" + out_html[ins:]
    else:
        out_html = top_bar + "\n" + out_html

    if bridge_html:
        main_open = re.search(r"<main\b[^>]*>", out_html, re.IGNORECASE)
        if main_open:
            ins_wb = main_open.start()
            out_html = out_html[:ins_wb] + bridge_html + "\n" + out_html[ins_wb:]
        elif "</main>" in out_html:
            out_html = out_html.replace("</main>", f"{bridge_html}\n</main>", 1)
        elif "</body>" in out_html:
            out_html = out_html.replace("</body>", f"{bridge_html}\n</body>", 1)
        else:
            out_html = out_html + "\n" + bridge_html

    tail_panels = f"{full_diff_html}\n{offline_tools}"
    if "</main>" in out_html:
        out_html = out_html.replace("</main>", f"</main>\n{tail_panels}", 1)
    else:
        out_html = out_html + "\n" + tail_panels

    scripts = (
        f'{action_dock}\n'
        f'<script type="application/json" id="osmp-model-projection-data">{_safe_json_for_script(embed_data)}</script>\n'
        f"{delta_dialog}\n{_MODEL_WORKBENCH_JS}"
    )
    if "</body>" in out_html:
        out_html = out_html.replace("</body>", f"\n{scripts}\n</body>", 1)
    elif "</BODY>" in out_html:
        out_html = out_html.replace("</BODY>", f"\n{scripts}\n</BODY>", 1)
    else:
        out_html = out_html + "\n" + scripts
    return out_html


def render_model_html(
    model_or_root,
    output_path=None,
    *,
    mode: str = "project",
    target_model: dict | None = None,
    delta: dict | None = None,
    collab_state: dict | None = None,
    candidates: dict | None = None,
    drift_report: dict | None = None,
    focus_id: str | None = None,
    root: Path | str | None = None,
    cache_dir: Path | str | None = None,
    live_config: dict | None = None,
    change_dir: Path | None = None,
    candidate_id: str | None = None,
    discovery_candidates: dict | None = None,
) -> tuple[int, list[str], str]:
    """复用 Archify CLI 渲染 project / co_creation / change_review 三种持久化模型视图。

    注意：绝不将 live_config 中的 token 写入磁盘；需实时回流时由服务端在内存调用 inject_model_live_session。
    """
    lines: list[str] = []
    if mode not in model_projection.VIEW_MODES:
        rc = fail(
            lines,
            f"view:不支持的模型视图模式 {mode!r}，允许值为 {model_projection.VIEW_MODES}",
            "view:archify编译失败",
        )
        return rc, lines, ""

    effective_root: Path | None
    if root is not None:
        effective_root = Path(root).resolve()
    elif isinstance(model_or_root, (Path, str)):
        effective_root = Path(model_or_root).resolve()
    else:
        effective_root = None

    if output_path is not None:
        out_file = Path(output_path).resolve()
    elif effective_root is not None:
        out_file = effective_root / "openspec" / "model" / "views" / f"{mode}.html"
    else:
        out_file = Path(tempfile.gettempdir()) / f"osmp-model-view-{mode}.html"

    cli_cmd, cli_err = resolve_archify_cli()
    if not cli_cmd:
        rc = fail(
            lines,
            f"view:archify依赖缺失 {cli_err}（请安装 tt-a1i/archify v3.4+ 或设置 OSMP_ARCHIFY_BIN）",
            "view:archify依赖缺失",
        )
        return rc, lines, ""

    if os.environ.get("OSMP_ARCHIFY_FORCE_FAIL", "").strip() == "1":
        rc = fail(lines, "view:archify编译失败 OSMP_ARCHIFY_FORCE_FAIL=1", "view:archify编译失败")
        return rc, lines, ""

    try:
        proj = model_projection.project_views(
            model_or_root,
            mode=mode,
            target_model=target_model,
            delta=delta,
            collab_state=collab_state,
            candidates=candidates,
            drift_report=drift_report,
            focus_id=focus_id,
            root=effective_root,
            output_name=out_file.name,
        )
    except Exception as exc:
        rc = fail(lines, f"view:模型投影失败 {exc}", "view:archify编译失败")
        return rc, lines, ""

    dr_obj = drift_report if isinstance(drift_report, dict) else {}
    proj["drift_report"] = dr_obj
    proj["drift_findings"] = dr_obj.get("findings") or []
    proj["blocking_findings"] = dr_obj.get("blocking_findings") or []
    proj["background_findings"] = dr_obj.get("background_findings") or []
    proj["has_blocking_drift"] = bool(dr_obj.get("has_blocking_drift"))
    cdir_path = Path(change_dir).resolve() if change_dir is not None else None
    proj["change_dir"] = str(cdir_path or "")
    proj["change_id"] = cdir_path.name if cdir_path is not None else (effective_root.name if effective_root is not None else "project")
    proj["candidate_id"] = candidate_id
    if cdir_path is not None and ((cdir_path / "LOGICAL_PLAN.html").is_file() or (cdir_path / "plan.json").is_file()):
        proj["has_plan_view"] = True
        proj["plan_view_url"] = "/plan"
    if isinstance(candidates, dict):
        proj["candidates"] = candidates
    if isinstance(discovery_candidates, dict):
        proj["discovery_candidates"] = discovery_candidates
    inspected_model = target_model if isinstance(target_model, dict) else (model_or_root if isinstance(model_or_root, dict) else None)
    if inspected_model is None and effective_root is not None:
        import discovery_engine
        try:
            inspected_model = discovery_engine.load_model(effective_root)
        except Exception:
            inspected_model = None
    ev_details_map = _extract_evidence_details(inspected_model, drift_report=drift_report)
    if isinstance(delta, dict):
        for op_item in delta.get("operations") or []:
            if isinstance(op_item, dict) and op_item.get("op") == "add":
                val = op_item.get("value")
                if isinstance(val, dict) and val.get("kind") == "evidence" and val.get("id"):
                    ev_details_map.update(_extract_evidence_details({"evidence": [val]}, drift_report=drift_report))
    proj["evidence_details"] = ev_details_map
    if collab_state or discovery_candidates or candidates:
        import discovery_engine
        eff_collab = collab_state or {}
        base = model_or_root if isinstance(model_or_root, dict) else discovery_engine.load_model(effective_root)
        choices = dict(eff_collab.get("alternatives") or {})
        choices.update(discovery_candidates if discovery_candidates is not None else (candidates or {}))
        proj["discovery"] = discovery_engine.derive_actions(base, eff_collab, candidates=choices, drift_report=drift_report)
        proj["collaboration"] = eff_collab
    elif isinstance(collab_state, dict):
        proj["collaboration"] = collab_state
    proj["candidate_summaries"] = _collect_candidate_summaries(
        proj,
        active_candidate_id=str(candidate_id or ""),
        selected_candidate=str((proj.get("collaboration") or {}).get("selected_candidate") or ""),
    )
    explainer_doc = proj["explainer_doc"]
    if isinstance(explainer_doc, dict) and isinstance(explainer_doc.get("meta"), dict):
        explainer_doc["meta"]["feedback_links"] = False
    base_spec = _sanitize_arch_spec_details(proj["base_architecture_spec"], "architecture-base.html")
    head_spec = _sanitize_arch_spec_details(proj["head_architecture_spec"], "architecture-head.html")
    merged_spec = _sanitize_arch_spec_details(proj["merged_architecture_spec"], "architecture-merged.html")

    version_salt = _archify_version_salt(cli_cmd)
    cache_override = Path(cache_dir).resolve() if cache_dir is not None else None
    delta_html = ""
    delta_rel_name = ""

    with tempfile.TemporaryDirectory(prefix="osmp-model-archify-") as stage_tmp:
        stage = Path(stage_tmp)
        exp_json = stage / f"{mode}.explainer.json"
        exp_html = stage / f"{mode}.explainer.html"
        exp_text = json.dumps(explainer_doc, ensure_ascii=False, indent=2)
        exp_json.write_text(exp_text, encoding="utf-8")

        exp_ok, exp_err = _run_archify_cached(
            cli_cmd=cli_cmd,
            version_salt=version_salt,
            kind=f"model-explainer-{mode}",
            canonical_key_text=exp_text,
            sub_args=[
                "finalize",
                "explainer",
                str(exp_json),
                str(exp_html),
                "--no-update-notice",
                "--writing",
                "off",
                "--json",
            ],
            out_file=exp_html,
            cache_dir_override=cache_override,
        )
        if not exp_ok:
            rc = fail(lines, f"view:archify编译失败 model-explainer({mode}): {exp_err}", "view:archify编译失败")
            return rc, lines, ""

        has_arch_components = bool((base_spec.get("components") or []) or (head_spec.get("components") or []))
        if mode == "change_review" and isinstance(proj.get("diff_summary"), dict) and has_arch_components:
            base_json = stage / "base.architecture.json"
            head_json = stage / "head.architecture.json"
            merged_json = stage / "merged.architecture.json"
            raw_delta_path = stage / "architecture-delta.html"
            base_text = json.dumps(base_spec, ensure_ascii=False, indent=2)
            head_text = json.dumps(head_spec, ensure_ascii=False, indent=2)
            merged_text = json.dumps(merged_spec, ensure_ascii=False, indent=2)
            base_json.write_text(base_text, encoding="utf-8")
            head_json.write_text(head_text, encoding="utf-8")
            merged_json.write_text(merged_text, encoding="utf-8")

            delta_ok, delta_err = _run_archify_cached(
                cli_cmd=cli_cmd,
                version_salt=version_salt,
                kind="model-arch-delta",
                canonical_key_text=f"{base_text}\n---\n{head_text}",
                sub_args=[
                    "compare",
                    "architecture",
                    str(base_json),
                    str(head_json),
                    str(raw_delta_path),
                    "--json",
                ],
                out_file=raw_delta_path,
                cache_dir_override=cache_override,
            )
            if not delta_ok and ("no-shared-component-id" in delta_err or not (base_spec.get("components") and head_spec.get("components"))):
                delta_ok, delta_err = _run_archify_cached(
                    cli_cmd=cli_cmd,
                    version_salt=version_salt,
                    kind="model-arch-merged-fallback",
                    canonical_key_text=merged_text,
                    sub_args=[
                        "finalize",
                        "architecture",
                        str(merged_json),
                        str(raw_delta_path),
                        "--no-update-notice",
                        "--json",
                    ],
                    out_file=raw_delta_path,
                    cache_dir_override=cache_override,
                )
            if not delta_ok:
                rc = fail(lines, f"view:archify编译失败 model-arch-delta: {delta_err}", "view:archify编译失败")
                return rc, lines, ""
            delta_html = raw_delta_path.read_text(encoding="utf-8")
            delta_rel_name = f"{out_file.stem}.architecture-delta.html"

        raw_explainer_html = exp_html.read_text(encoding="utf-8")

    final_html = _inject_model_workbench(
        raw_explainer_html,
        proj,
        mode=mode,
        root_path=effective_root,
        delta_html=delta_html,
        delta_rel_name=delta_rel_name,
        focus_id=focus_id,
    )
    if isinstance(live_config, dict) and live_config.get("endpoint"):
        # 仅记录非敏感端点配置（token 绝不落盘，由服务端内存 inject_model_live_session 注入）
        safe_endpoint = str(live_config["endpoint"]).strip()
        if safe_endpoint:
            final_html = final_html.replace(
                "</head>",
                f'<script id="osmp-model-endpoint-hint">window.__OSMP_MODEL_ENDPOINT__ = {_safe_json_for_script(safe_endpoint)};</script>\n</head>',
                1,
            )

    if delta_html and delta_rel_name:
        _atomic_write_text(out_file.with_name(delta_rel_name), delta_html)
    _atomic_write_text(out_file, final_html)
    ok(lines, f"view:已生成模型审阅视图 {out_file.name} ({mode})", "view:渲染成功")
    return 0, lines, str(out_file)


def check_view_drift(change_dir) -> tuple[int, list[str]]:
    """核验 view-manifest.json、磁盘产物 SHA-256 与实时 6-Hash 真源信封是否一致。"""
    cdir = Path(change_dir).resolve()
    archify_dir = cdir / ".osmp" / "archify"
    manifest_path = archify_dir / "view-manifest.json"
    if not manifest_path.is_file():
        return 1, [f"DRIFT 缺少清单 {manifest_path}"]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return 1, [f"DRIFT 清单不可解析: {exc}"]
    if not isinstance(manifest, dict):
        return 1, ["DRIFT 清单格式非 JSON 对象"]

    html_path = cdir / "LOGICAL_PLAN.html"
    delta_path = archify_dir / "ARCHITECTURE_DELTA.html"
    if not html_path.is_file():
        return 1, [f"DRIFT 缺少 {html_path}"]
    if not delta_path.is_file():
        return 1, [f"DRIFT 缺少 {delta_path}"]

    drifts: list[str] = []
    if _sha256_file(html_path) != str(manifest.get("logical_plan_html_sha256") or ""):
        drifts.append("LOGICAL_PLAN.html SHA-256 与清单不一致")
    if _sha256_file(delta_path) != str(manifest.get("architecture_delta_html_sha256") or ""):
        drifts.append("ARCHITECTURE_DELTA.html SHA-256 与清单不一致")

    try:
        live_env = plan_ir.compute_truth_envelope(str(cdir))
    except Exception as exc:
        return 1, [f"DRIFT 无法计算实时 6-Hash 真源信封: {exc}"]

    recorded_env = manifest.get("truth_envelope") if isinstance(manifest.get("truth_envelope"), dict) else {}
    for key, val in live_env.items():
        if str(recorded_env.get(key) or "") != str(val):
            drifts.append(f"truth_envelope.{key} 漂移")

    if drifts:
        return 1, [f"DRIFT {d}" for d in drifts]
    return 0, ["OK view-manifest 与实时 6-Hash 真源及磁盘产物一致"]


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) < 1:
        print("usage: logical_view.py <change-dir> [--out FILE]")
        return 2
    change_dir = args[0]
    out_file = None
    if "--out" in args:
        idx = args.index("--out")
        if idx + 1 >= len(args):
            print("usage: logical_view.py <change-dir> [--out FILE]")
            return 2
        out_file = args[idx + 1]
    rc, lines, _ = render_html(change_dir, output_path=out_file)
    print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
