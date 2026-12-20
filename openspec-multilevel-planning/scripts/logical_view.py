#!/usr/bin/env python3
"""基于 Archify 一等硬依赖的一页式证据控制台原子编译器（logical_view）。

依赖边界：仅导入 Python 标准库、plan_ir、leaf 与 verdict；不反向导入 osmp、plan_compile 或 ephemeral_engine。
"""
from __future__ import annotations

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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import leaf  # noqa: E402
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
_OP_ZH_LABELS = {
    "add": "新增",
    "modify": "调整",
    "remove": "移除",
    "keep": "关联模块",
}
_NODE_MAJOR_RE = re.compile(r"^v?(\d+)")
_INLINE_SPECIAL_RE = re.compile(r"([\\`*])|(~~)|(!\[)|(<(?=/??[A-Za-z]|!--))|(\]\()")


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
    rows = leaf.read_ledger(str(change_dir))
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
        }
    locked_sha = str(lock.get("semantic_sha256", ""))
    locked_ack = str(lock.get("ack_digest", ""))
    is_valid = (
        locked_sha == current_sha
        and bool(locked_ack)
        and locked_ack == current_ack
    )
    status = "SIGNED" if is_valid else "DRIFTED"
    return {
        "status": status,
        "current_sha256": current_sha,
        "locked_sha256": locked_sha,
        "current_ack_digest": current_ack,
        "locked_ack_digest": locked_ack,
        "signed_at": str(lock.get("signed_at", "")),
        "base_commit": str(lock.get("base_commit", "")),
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
) -> tuple[bool, str]:
    use_cache = _cache_enabled()
    cache_path: Path | None = None
    if use_cache:
        digest = _sha256_text(f"{version_salt}:{kind}:{canonical_key_text}")
        cdir = _cache_dir()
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
        counterexamples.append({
            "id": cid,
            "kind": kind,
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
            "existing_ruling": rulings_map.get(cid),
        })

    return {
        "present": True,
        "hard_blocks": hard_blocks,
        "counterexamples": counterexamples,
        "rulings_map": rulings_map,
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
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 3] + "..."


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
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        return fallback
    if limit is not None and len(cleaned) > limit:
        return cleaned[: max(1, limit - 1)].rstrip() + "…"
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
        label = plan_ir._compact_node_phrase(label_src, max_chars=8, is_question=False) or "核心模块"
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
        expl = _clean_brief_plain(w.get("explanation"), limit=180, fallback=title)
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

    return spec, step_items, {v: k for k, v in raw_to_safe.items()}


def _short_clause(text, limit: int, fallback: str) -> str:
    cleaned = plan_ir.strip_coding_noise(_sanitize_display_text(text))
    cleaned = " ".join(cleaned.split()).strip(" 。；;，,、：:")
    if not cleaned:
        return fallback
    return cleaned[:limit].rstrip("的与和及于至") or fallback


def _fit_archify_px(text, max_px: float, fallback: str) -> str:
    """按 Archify 中英文像素估算值安全裁剪节点短标，避免超出 node.width 报渲染错误。"""
    cleaned = plan_ir.strip_coding_noise(_sanitize_display_text(text))
    cleaned = " ".join(cleaned.split()).strip(" 。；;，,、：:")
    if not cleaned:
        cleaned = fallback
    acc = 0.0
    out: list[str] = []
    for ch in cleaned:
        w = 13.8 if ord(ch) > 127 else 7.6
        if acc + w > max_px and out:
            break
        out.append(ch)
        acc += w
    return "".join(out).rstrip("的与和及于至") or fallback


def _build_algorithm_diagram_spec(
    alg: dict,
    diag_id: str,
    title: str,
    preserve_explicit_text: bool,
) -> tuple[str, dict, list[dict], dict]:
    """编译第三幕同源机理真图：sequence -> decision_flow 分叉图；state_machine -> lifecycle 状态图。"""
    gm = alg.get("graph_model") if isinstance(alg.get("graph_model"), dict) else None
    raw_steps = [s for s in (alg.get("steps") or []) if isinstance(s, dict)]
    if not raw_steps:
        pre = str(alg.get("preconditions") or "").strip() or "接收输入并检查前置边界条件"
        mechs = [str(m).strip() for m in (alg.get("core_mechanics") or []) if str(m).strip()]
        inv = str(alg.get("invariants") or "").strip() or "保持核心契约闭合且零状态丢失"
        raw_steps = plan_ir._build_algorithm_steps(pre, mechs or ["执行核心状态委托与校验机制"], inv)

    def _fmt_step_text(val: str, limit: int, fallback: str) -> str:
        if preserve_explicit_text:
            return _sanitize_display_text(val).strip() or fallback
        return _clean_brief_plain(val, limit=limit, fallback=fallback)

    # 情形 B：state_lifecycle -> Archify v3 lifecycle 状态转移图（<=5 态，mainPath 2..3 态）
    if gm and gm.get("kind") == "state_lifecycle":
        states_in = [s for s in (gm.get("states") or []) if isinstance(s, dict) and s.get("id")]
        trs_in = [t for t in (gm.get("transitions") or []) if isinstance(t, dict) and t.get("from") and t.get("to")]
        main_path = [str(x) for x in (gm.get("main_path") or []) if str(x)]
        valid_sids = {str(s["id"]) for s in states_in}
        main_path = [sid for sid in main_path if sid in valid_sids][:3]
        if 2 <= len(states_in) <= 5 and trs_in and len(main_path) >= 2:
            lc_states = [
                {
                    "id": str(s["id"]),
                    "type": str(s.get("type") or "active"),
                    "label": _short_clause(s.get("label") or s["id"], 9, "受控状态"),
                }
                for s in states_in
            ]
            lc_transitions = [
                {
                    "id": str(t["id"]),
                    "from": str(t["from"]),
                    "to": str(t["to"]),
                    "label": _short_clause(t.get("label") or "状态迁移", 8, "状态迁移"),
                    "variant": str(t.get("variant") or "default"),
                    "change": str(t.get("change") or "unchanged"),
                    "detail": _sanitize_display_text(t.get("detail") or ""),
                }
                for t in trs_in
                if str(t["from"]) in valid_sids and str(t["to"]) in valid_sids and str(t["from"]) != str(t["to"])
            ]
            if lc_transitions:
                lc_spec = {
                    "schema_version": 3,
                    "diagram_type": "lifecycle",
                    "meta": {
                        "title": _clean_brief_plain(title, limit=24, fallback="状态生命周期"),
                        "output": f"{diag_id}.html",
                        "feedback_links": False,
                    },
                    "mainPath": main_path,
                    "states": lc_states,
                    "transitions": lc_transitions,
                }
                gm_targets = [t for t in (gm.get("step_targets") or []) if isinstance(t, dict)]
                step_items: list[dict] = []
                for idx, rs in enumerate(raw_steps[:6]):
                    disp_lbl = _fmt_step_text(str(rs.get("label") or ""), 18, "状态判据校验")
                    disp_dtl = _fmt_step_text(str(rs.get("detail") or disp_lbl), 220, disp_lbl)
                    tgt_node = ""
                    if idx < len(gm_targets):
                        cand = str(gm_targets[idx].get("node_id") or "")
                        if cand in valid_sids:
                            tgt_node = cand
                    if not tgt_node:
                        tgt_node = lc_states[min(idx, len(lc_states) - 1)]["id"]
                    step_items.append({
                        "text": _escape_inline_md(disp_lbl),
                        "detail": _escape_inline_md(disp_dtl),
                        "target": {"diagram": diag_id, "node": tgt_node},
                    })
                return "lifecycle", lc_spec, step_items, {
                    "kind": "lifecycle",
                    "diag_id": diag_id,
                    "node_to_raw_state": {str(s["id"]): str(s.get("raw_state") or s["id"]) for s in states_in},
                }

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
    total = min(len(raw_steps), 6)
    for idx, rs in enumerate(raw_steps[:total]):
        disp_lbl = _fmt_step_text(str(rs.get("label") or ""), 18, "核心判据校验")
        disp_dtl = _fmt_step_text(str(rs.get("detail") or disp_lbl), 220, disp_lbl)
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
    return "workflow", spec, step_items, {
        "kind": "decision_flow",
        "diag_id": diag_id,
        "node_to_role": {v: k for k, v in id_lookup.items()},
    }


def _build_single_adr_fork_spec(tr: dict, diag_id: str, idx: int = 0) -> tuple[dict, dict]:
    """为单条 ADR 构造高清 2 泳道 × 3 列岔路口分叉图 spec（node width=132，零残字）。"""
    adr_id = str(tr.get("adr_id") or f"ADR-{idx + 1}")
    uid = str(tr.get("unit_id") or f"unit:adr:{adr_id}")
    l_main = f"la_tr_{idx + 1}"
    l_rej = f"la_tr_{idx + 1}_rej"

    topic_raw = str(tr.get("topic") or adr_id)
    chosen_raw = str(tr.get("chosen") or "采纳既定方案")
    rejected_raw = str(tr.get("rejected") or "未声明否定备选")
    impact_raw = str(tr.get("impact") or "限定在既定模块边界")

    rej_parts = re.split(r"[（(]", rejected_raw, maxsplit=1)
    tr_nw = 132
    tr_lbl_px = float(tr_nw - 14)

    lane_tag = plan_ir._compact_node_phrase(topic_raw, max_chars=7, is_question=False) or "决策主线"
    q_label_core = plan_ir._compact_node_phrase(topic_raw, max_chars=8, is_question=True).rstrip("？?")
    q_label = _fit_archify_px(q_label_core or "关键取舍", float(tr_nw - 22), "关键取舍").rstrip("？?") + "?"
    yes_label = _fit_archify_px(
        plan_ir._compact_node_phrase(chosen_raw, max_chars=8, is_question=False),
        tr_lbl_px,
        "采纳方案",
    )
    no_label = _fit_archify_px(
        plan_ir._compact_node_phrase(rej_parts[0], max_chars=8, is_question=False),
        tr_lbl_px,
        "淘汰备选",
    )
    no_sub_raw = rej_parts[1].rstrip("）)") if len(rej_parts) > 1 else rejected_raw
    no_sublabel = _fit_archify_px(
        plan_ir._compact_node_phrase(no_sub_raw, max_chars=7, is_question=False),
        float(tr_nw - 18),
        "代价较高",
    )
    imp_label = _fit_archify_px(
        plan_ir._compact_node_phrase(impact_raw, max_chars=8, is_question=False),
        tr_lbl_px,
        "影响边界",
    )

    n_reg = _IdRegistry()
    e_reg = _IdRegistry()
    q_id = n_reg.claim(f"tr_{idx + 1}_q")
    yes_id = n_reg.claim(f"tr_{idx + 1}_yes")
    no_id = n_reg.claim(f"tr_{idx + 1}_no")
    imp_id = n_reg.claim(f"tr_{idx + 1}_imp")

    spec = {
        "schema_version": 2,
        "diagram_type": "workflow",
        "meta": {
            "title": _clean_brief_plain(plan_ir._extract_clean_complete_sentence(topic_raw, max_len=24).rstrip("。"), limit=24, fallback=adr_id),
            "output": f"{diag_id}.html",
            "feedback_links": False,
            "legend": {"mode": "hidden"},
        },
        "lanes": [
            {"id": l_main, "label": lane_tag},
            {"id": l_rej, "label": "淘汰对照"},
        ],
        "nodes": [
            {
                "id": q_id,
                "lane": l_main,
                "col": 0,
                "type": "security",
                "label": q_label,
                "width": tr_nw,
                "detail": _clean_brief_plain(topic_raw, limit=48, fallback=q_label),
            },
            {
                "id": yes_id,
                "lane": l_main,
                "col": 1,
                "type": "backend",
                "label": yes_label,
                "width": tr_nw,
                "change": "added",
                "detail": _clean_brief_plain(chosen_raw, limit=48, fallback="采纳方案"),
            },
            {
                "id": no_id,
                "lane": l_rej,
                "col": 1,
                "type": "backend",
                "label": no_label,
                "sublabel": no_sublabel,
                "width": tr_nw,
                "change": "removed",
                "detail": _clean_brief_plain(rejected_raw, limit=48, fallback="淘汰备选"),
            },
            {
                "id": imp_id,
                "lane": l_main,
                "col": 2,
                "type": "security",
                "label": imp_label,
                "width": tr_nw,
                "change": "modified",
                "detail": _clean_brief_plain(impact_raw, limit=48, fallback="影响边界"),
            },
        ],
        "edges": [
            {"id": e_reg.claim(f"te_{idx + 1}_yes"), "from": q_id, "to": yes_id, "label": "采纳", "variant": "emphasis"},
            {"id": e_reg.claim(f"te_{idx + 1}_no"), "from": q_id, "to": no_id, "label": "放弃", "variant": "dashed"},
            {"id": e_reg.claim(f"te_{idx + 1}_imp"), "from": yes_id, "to": imp_id, "label": "影响", "variant": "default"},
        ],
    }
    meta = {
        "unit_id": uid,
        "adr_id": adr_id,
        "diag_id": diag_id,
        "q_id": q_id,
        "yes_id": yes_id,
        "no_id": no_id,
        "imp_id": imp_id,
    }
    return spec, meta


def _build_tradeoffs_fork_spec(
    tradeoffs: list[dict],
    diag_id: str,
    id_reg: _IdRegistry | None = None,
) -> tuple[dict, list[dict], dict[str, str], dict[str, dict], list[dict]]:
    """为每条 ADR 生成专属 2 泳道 × 3 列高清岔路口图：第 1 条入主图，第 2..N 条入 extra_adr_specs。"""
    ordered = sorted(
        [t for t in tradeoffs if isinstance(t, dict)],
        key=lambda item: (0 if item.get("high_risk") else 1),
    )
    if not ordered:
        ordered = [{
            "adr_id": "ADR-AUTO",
            "unit_id": "unit:adr:ADR-AUTO",
            "topic": "延续既有核心契约边界",
            "chosen": "保持既定架构主权",
            "rejected": "引入冗余双写路径（风险过高）",
            "impact": "影响限定在已声明模块内",
        }]

    step_items: list[dict] = []
    unit_to_fork_node: dict[str, str] = {}
    adr_fork_meta: dict[str, dict] = {}
    extra_adr_specs: list[dict] = []
    first_spec: dict = {}

    for idx, tr in enumerate(ordered):
        adr_id = str(tr.get("adr_id") or f"ADR-{idx + 1}")
        uid = str(tr.get("unit_id") or f"unit:adr:{adr_id}")
        cur_diag_id = diag_id if idx == 0 else (id_reg.claim(f"diag_adr_fork_{idx + 1}") if id_reg else f"{diag_id}_{idx + 1}")
        spec, meta = _build_single_adr_fork_spec(tr, cur_diag_id, idx=idx)
        unit_to_fork_node[uid] = meta["q_id"]
        adr_fork_meta[uid] = meta
        if idx == 0:
            first_spec = spec
        else:
            extra_panel_id = id_reg.claim(f"panel_adr_fork_{idx + 1}") if id_reg else f"panel_adr_fork_{idx + 1}"
            extra_adr_specs.append({
                "unit_id": uid,
                "adr_id": adr_id,
                "panel_id": extra_panel_id,
                "diag_id": cur_diag_id,
                "title": spec["meta"]["title"],
                "spec": spec,
            })

        topic_raw = str(tr.get("topic") or adr_id)
        impact_raw = str(tr.get("impact") or "限定在既定模块边界")
        step_entry: dict = {
            "text": _escape_inline_md(
                plan_ir._extract_clean_complete_sentence(topic_raw, max_len=24).rstrip("。") or adr_id
            ),
            "detail": _escape_inline_md(
                plan_ir._extract_clean_complete_sentence(impact_raw, max_len=56) or "承担对应迁移成本。"
            ),
        }
        # 仅首条 ADR 的 diagram 存在于主 explainer_doc 中，避免 Archify 校验报悬空 target。
        if idx == 0:
            step_entry["target"] = {"diagram": cur_diag_id, "node": meta["q_id"]}
        step_items.append(step_entry)

    return first_spec, step_items, unit_to_fork_node, adr_fork_meta, extra_adr_specs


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

    goal_raw = _strip_banned_answer_words(_sanitize_display_text(bg.get("goal") or ""))
    if is_explicit and 0 < len(goal_raw) <= 56 and "…" not in goal_raw:
        goal = plan_ir._ensure_complete_period(goal_raw)
    else:
        goal = plan_ir._extract_clean_complete_sentence(goal_raw, max_len=56)
    goal = goal or "收敛高层设计与核心算法审阅视图。"

    pain_raw = _strip_banned_answer_words(_sanitize_display_text(bg.get("pain_point") or ""))
    pain = plan_ir._extract_clean_complete_sentence(pain_raw, max_len=68) or "审阅焦点与底层账目混排，难以快速抓住高层设计。"
    if pain.rstrip("。") == goal.rstrip("。"):
        pain = "审阅页信息过载且底层细节铺开，难以快速把握变更核心。"

    tech_summary = _synthesize_tech_overview_line(plan, brief, goal)

    scope_raw = _strip_banned_answer_words(_sanitize_display_text(bg.get("scope_boundary") or ""))
    scope_b = (
        plan_ir._extract_clean_complete_sentence(scope_raw, max_len=72, strip_leading_no=True)
        or "限定在已声明模块与契约边界内执行。"
    )

    reasons = [
        f"当前痛点：{pain}",
        f"技术概要：{tech_summary}",
        f"范围与边界：{scope_b}",
    ]

    status_key = "STAGE-B" if (stage_b.get("present") and stage_b.get("counterexamples")) else str(lock_info.get("status") or "UNSIGNED")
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


def _build_explainer_doc(
    plan: dict,
    proj: dict,
    lock_info: dict,
    orders: list,
    git_diff: dict,
    stage_b: dict,
    truth_envelope: dict,
    active_fb: dict | None,
) -> tuple[dict, dict[str, str], dict[str, dict], dict[str, str], list[dict], dict[str, str], dict]:
    """构造四幕规范化 Archify Explainer JSON，同时返回 panel_to_unit、panel_to_ce、act_tags、act3_meta、tradeoffs_fork_map 与 view_extras。"""
    id_reg = _IdRegistry(_ARCHIFY_RESERVED_IDS)
    panel_to_unit: dict[str, str] = {}
    panel_to_ce: dict[str, dict] = {}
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

    # 2. Stage-B 软反例（每条一面板，标题直接含 CE_ID，底栏稍后注入三态裁决区）
    for ce in stage_b.get("counterexamples") or []:
        cid = str(ce["id"])
        ce_pid = id_reg.claim(f"stage_b_ce_{cid}")
        panel_to_ce[ce_pid] = ce
        ce_blocks: list[dict] = [
            {
                "id": id_reg.claim(f"ce_cmp_{cid}"),
                "type": "comparison",
                "labelColumn": "维度",
                "columns": ["tree-base (St)", "Tree_cand (St+1)"],
                "rows": [
                    {
                        "id": id_reg.claim(f"ce_row_out_{cid}"),
                        "label": "输出对比",
                        "cells": [
                            {"text": _clean_text(ce.get("baseline_output"), "(空)"), "assessment": "good", "verdict": "基线"},
                            {"text": _clean_text(ce.get("candidate_output"), "(空)"), "assessment": "caution", "verdict": "候选"},
                        ],
                    },
                    {
                        "id": id_reg.claim(f"ce_row_in_{cid}"),
                        "label": "复现输入",
                        "cells": [
                            {"text": _clean_text(ce.get("repro_input"), "(无)")},
                            {"text": _clean_text(ce.get("location") or ce.get("file"), "(未标注位置)")},
                        ],
                    },
                ],
            }
        ]
        if ce.get("mutant_patch"):
            ce_blocks.append({
                "id": id_reg.claim(f"ce_patch_{cid}"),
                "type": "snippet",
                "language": "diff",
                "title": _clamp_short(f"{cid} 定位补丁", "patch"),
                "text": _sanitize_display_text(ce["mutant_patch"]),
            })
        ce_facts = [
            {"key": "反例 ID", "value": _clean_text(cid)},
            {"key": "类型", "value": _clean_text(ce.get("kind"))},
            {"key": "位置", "value": _clean_text(ce.get("location") or ce.get("file"), "-")},
            {"key": "摘要", "value": _clean_text(ce.get("title"), "-")},
        ]
        if ce.get("existing_ruling"):
            ce_facts.append({"key": "已登记裁决", "value": _escape_inline_md(json.dumps(ce["existing_ruling"], ensure_ascii=False))})
        ce_blocks.append({"id": id_reg.claim(f"ce_facts_{cid}"), "type": "facts", "entries": ce_facts})
        panels.append({
            "id": ce_pid,
            "title": _clamp_short(f"Stage-B 反例 {cid}：{ce.get('title', '')}", cid),
            "span": 12,
            "blocks": ce_blocks,
        })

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
    compact_arch_spec, arch_step_specs, arch_node_to_mod = _build_compact_arch_spec(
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
                    "core_mechanics": [_clean_brief_plain(u.get("impact_hint") or u.get("title") or "", limit=160, fallback="执行核心机制并校验边界")],
                    "invariants": "保持状态一致与契约闭合",
                },
                False,
            ))
            alg_covered_uids.add(uid)
    for supp_uid, supp_alg in supp_map.items():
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
                "core_mechanics": [_clean_brief_plain((brief.get("background_and_goals") or {}).get("goal") or "收口核心变更目标", limit=160)],
                "invariants": "变更后外部契约闭合且无未声明副作用",
            },
            False,
        ))

    first_act3_pid = ""
    act3_meta: list[dict] = []
    alg_node_meta: dict[str, dict] = {}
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
            _clamp_short(_sanitize_display_text(raw_title), "核心裁决机制")
            if preserve_explicit
            else _clean_brief_plain(raw_title, limit=48, fallback="核心裁决机制")
        )
        diag_id = id_reg.claim(f"diag_alg_{alg_slug}")
        d_type, d_spec, alg_step_specs, d_node_meta = _build_algorithm_diagram_spec(
            alg=alg,
            diag_id=diag_id,
            title=panel_title,
            preserve_explicit_text=preserve_explicit,
        )
        alg_node_meta[pid] = {
            "alg": alg,
            "unit_id": raw_uid,
            "title": panel_title,
            "d_type": d_type,
            "node_meta": d_node_meta,
            "step_targets": [
                str((it.get("target") or {}).get("node") or "")
                for it in alg_step_specs
            ],
        }
        act3_meta.append({
            "panel_id": pid,
            "unit_id": raw_uid,
            "title": panel_title,
            "diagram_type": d_type,
            "badge": "[状态生命周期图]" if d_type == "lifecycle" else "[判定分叉图]",
        })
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

    # 6. 第四幕：关键方案取舍与外部影响（每条 ADR 独立一张高清 2 泳道 × 3 列岔路口图，默认显示第 1 条）
    tradeoffs_pid = id_reg.claim("panel_tradeoffs_impact", preferred=_TRADEOFFS_PANEL_ID)
    act_tags[tradeoffs_pid] = "act-4-tradeoffs"
    tradeoffs_rows_preview = _build_tradeoffs_rows(norm, brief, units)
    tr_diag_id = id_reg.claim("diag_tradeoffs_fork")
    tr_spec, tr_step_specs, tradeoffs_fork_map, adr_fork_meta, extra_adr_specs = _build_tradeoffs_fork_spec(
        tradeoffs_rows_preview,
        tr_diag_id,
        id_reg=id_reg,
    )
    ordered_adr_rows = sorted(
        [t for t in tradeoffs_rows_preview if isinstance(t, dict)],
        key=lambda item: (0 if item.get("high_risk") else 1),
    )
    first_adr_uid = str(ordered_adr_rows[0].get("unit_id") or "") if ordered_adr_rows else ""
    if not first_adr_uid and adr_fork_meta:
        first_adr_uid = next(iter(adr_fork_meta.keys()))
    tr_step_items = []
    for idx, item in enumerate(tr_step_specs):
        step_obj = {
            "id": id_reg.claim(f"tr_step_{idx + 1}"),
            "text": item["text"],
            "detail": item["detail"],
        }
        if "target" in item:
            step_obj["target"] = item["target"]
        tr_step_items.append(step_obj)
    panels.append({
        "id": tradeoffs_pid,
        "title": "关键方案取舍与外部影响",
        "span": 12,
        "blocks": [
            {"id": id_reg.claim("tradeoffs_steps"), "type": "steps", "items": tr_step_items},
            {
                "id": tr_diag_id,
                "type": "diagram",
                "diagramType": "workflow",
                "spec": tr_spec,
            },
        ],
    })

    sources = [
        {"id": id_reg.claim("src_plan_json"), "title": f"plan.json ({norm.get('change', '')})", "path": "plan.json"},
    ]
    if stage_b.get("present"):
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
    view_extras = {
        "arch_pid": arch_pid,
        "arch_node_to_mod": arch_node_to_mod,
        "arch_step_nodes": [str((it.get("target") or {}).get("node") or "") for it in arch_step_specs],
        "alg_node_meta": alg_node_meta,
        "tradeoffs_pid": tradeoffs_pid,
        "first_adr_uid": first_adr_uid,
        "first_adr_diag_id": tr_diag_id,
        "ordered_adr_rows": ordered_adr_rows,
        "adr_fork_meta": adr_fork_meta,
        "extra_adr_specs": extra_adr_specs,
    }
    return doc, panel_to_unit, panel_to_ce, act_tags, act3_meta, tradeoffs_fork_map, view_extras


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
  .osmp-stage-b-box {
    margin: 0 var(--panel-pad, 20px) 16px; padding: 10px 12px;
    border: 1px solid #a21caf; border-radius: 8px;
    background: rgba(250, 232, 255, 0.35); font-size: 12px;
  }
  [data-theme="dark"] .osmp-stage-b-box { background: rgba(134, 25, 143, 0.18); }
  .osmp-ruling-choices { display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 8px; }
  .osmp-ruling-extra { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 6px; }
  .osmp-ruling-extra input, .osmp-ruling-extra select, .osmp-ruling-extra textarea {
    font: inherit; padding: 4px 6px; border: 1px solid #94a3b8; border-radius: 4px; background: #ffffff; color: #0f172a;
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
  .osmp-tradeoffs-table {
    width: 100%; border-collapse: collapse; font-size: 13px; line-height: 1.5;
  }
  .osmp-tradeoffs-table th, .osmp-tradeoffs-table td {
    padding: 9px 12px; border-bottom: 1px solid #cbd5e1; vertical-align: middle; text-align: left;
  }
  [data-theme="dark"] .osmp-tradeoffs-table th,
  [data-theme="dark"] .osmp-tradeoffs-table td { border-bottom-color: #334155; }
  .osmp-tradeoffs-table th { font-weight: 700; white-space: nowrap; }
  .osmp-tradeoffs-table .osmp-unit-notes { margin: 6px 0 0; }
  .osmp-tradeoffs-strip {
    margin: 12px var(--panel-pad, 20px) 16px;
    padding: 8px 12px;
    border-top: 1px dashed #cbd5e1;
  }
  [data-theme="dark"] .osmp-tradeoffs-strip { border-top-color: #334155; }
  .osmp-adr-indicator {
    display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 999px;
    font-size: 11px; font-weight: 600; white-space: nowrap;
    background: #e2e8f0; color: #334155;
  }
  tr.osmp-tradeoff-row.is-adr-active .osmp-adr-indicator {
    background: #2563eb; color: #ffffff;
  }
  [data-theme="dark"] .osmp-adr-indicator { background: #334155; color: #e2e8f0; }
  [data-theme="dark"] tr.osmp-tradeoff-row.is-adr-active .osmp-adr-indicator { background: #2563eb; color: #ffffff; }
  .osmp-adr-fig-slot[hidden] { display: none !important; }
  tr.osmp-tradeoff-row { cursor: pointer; transition: background .15s ease; }
  tr.osmp-tradeoff-row:hover { background: rgba(37, 99, 235, 0.04); }
  tr.osmp-tradeoff-row.is-adr-active { background: rgba(37, 99, 235, 0.07); }
  tr.osmp-tradeoff-row.osmp-focused { outline: 2px solid #2563eb; outline-offset: -1px; background: rgba(37, 99, 235, 0.08); }
  .osmp-alg-switcher {
    display: flex; flex-wrap: wrap; gap: 8px;
    margin: 0 var(--panel-pad, 20px) 12px;
    padding: 8px 0 6px;
    border-bottom: 1px dashed #cbd5e1;
  }
  [data-theme="dark"] .osmp-alg-switcher { border-bottom-color: #334155; }
  .osmp-alg-tab {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 5px 11px; border-radius: 8px;
    border: 1px solid #cbd5e1; background: #f8fafc; color: #0f172a;
    font: 600 12px/1.3 sans-serif; cursor: pointer;
  }
  .osmp-alg-tab:hover { border-color: #2563eb; }
  .osmp-alg-tab.is-active { background: #2563eb; color: #ffffff; border-color: #2563eb; }
  [data-theme="dark"] .osmp-alg-tab { background: #1e293b; color: #e2e8f0; border-color: #475569; }
  [data-theme="dark"] .osmp-alg-tab.is-active { background: #2563eb; color: #ffffff; border-color: #2563eb; }
  .osmp-alg-badge {
    display: inline-block; padding: 1px 5px; border-radius: 4px;
    font-size: 10px; font-weight: 700;
    background: rgba(15, 23, 42, 0.08); color: inherit;
  }
  .osmp-alg-tab.is-active .osmp-alg-badge { background: rgba(255, 255, 255, 0.22); }
  .osmp-alg-check {
    display: inline-flex; align-items: center; justify-content: center;
    width: 15px; height: 15px; border-radius: 999px;
    font-size: 10px; font-weight: 800; line-height: 1;
    background: #16a34a; color: #ffffff;
  }
  .osmp-alg-check[hidden] { display: none !important; }
  section.panel.osmp-alg-folded { display: none !important; }
  ol.osmp-progressive-steps > li {
    cursor: pointer;
    transition: background .15s ease;
    padding: 6px 10px 14px 38px !important;
    border-radius: 8px;
  }
  ol.osmp-progressive-steps > li::before { top: 7px; }
  ol.osmp-progressive-steps > li:not(:last-child)::after { top: 35px; }
  ol.osmp-progressive-steps > li > p { display: none; }
  ol.osmp-progressive-steps > li.is-step-open {
    padding: 6px 10px 14px 38px !important;
    background: rgba(37, 99, 235, 0.06);
    border-radius: 8px;
    box-shadow: inset 3px 0 0 var(--accent, #2563eb);
  }
  [data-theme="dark"] ol.osmp-progressive-steps > li.is-step-open {
    background: rgba(59, 130, 246, 0.14);
  }
  .osmp-inspector-drawer {
    margin: 12px var(--panel-pad, 20px) 14px;
    padding: 12px 14px;
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    background: rgba(248, 250, 252, 0.92);
    font-size: 12.5px;
    line-height: 1.55;
    transition: box-shadow .25s ease, border-color .25s ease;
  }
  .osmp-inspector-drawer:empty { display: none; }
  .osmp-inspector-drawer.is-collapsed {
    margin: 6px var(--panel-pad, 20px) 10px;
    padding: 0;
    border: 0;
    background: transparent;
  }
  .osmp-inspector-drawer.is-flash {
    border-color: #2563eb;
    box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.16);
  }
  [data-theme="dark"] .osmp-inspector-drawer {
    background: rgba(15, 23, 42, 0.72);
    border-color: #334155;
    color: #e2e8f0;
  }
  [data-theme="dark"] .osmp-inspector-drawer.is-collapsed {
    border: 0;
    background: transparent;
  }
  .osmp-inspector-prompt {
    display: flex; align-items: center; justify-content: center;
    width: 100%; height: 32px; min-height: 32px; padding: 0 12px;
    border: 1px dashed #94a3b8; border-radius: 8px;
    background: rgba(248, 250, 252, 0.72); color: #475569;
    font: 500 12px/1.2 sans-serif; cursor: pointer;
    transition: border-color .15s ease, color .15s ease, background .15s ease;
  }
  .osmp-inspector-prompt:hover {
    border-color: #2563eb; color: #1e40af; background: rgba(239, 246, 255, 0.9);
  }
  [data-theme="dark"] .osmp-inspector-prompt {
    border-color: #475569; background: rgba(15, 23, 42, 0.55); color: #cbd5e1;
  }
  [data-theme="dark"] .osmp-inspector-prompt:hover {
    border-color: #60a5fa; color: #bfdbfe; background: rgba(30, 58, 138, 0.25);
  }
  .osmp-inspector-close {
    margin-left: auto;
    display: inline-flex; align-items: center;
    padding: 2px 8px; border-radius: 6px;
    border: 1px solid #cbd5e1; background: #ffffff; color: #475569;
    font: 600 11px/1.3 sans-serif; cursor: pointer;
  }
  .osmp-inspector-close:hover {
    border-color: #2563eb; color: #1e40af; background: #eff6ff;
  }
  [data-theme="dark"] .osmp-inspector-close {
    border-color: #475569; background: #1e293b; color: #cbd5e1;
  }
  [data-theme="dark"] .osmp-inspector-close:hover {
    border-color: #60a5fa; color: #bfdbfe; background: rgba(30, 58, 138, 0.35);
  }
  .osmp-inspector-head {
    display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
    margin-bottom: 10px; padding-bottom: 6px;
    border-bottom: 1px dashed #cbd5e1;
  }
  [data-theme="dark"] .osmp-inspector-head { border-bottom-color: #334155; }
  .osmp-inspector-badge {
    display: inline-flex; align-items: center; padding: 2px 7px; border-radius: 999px;
    font-size: 11px; font-weight: 700; background: #dbeafe; color: #1e40af;
  }
  [data-theme="dark"] .osmp-inspector-badge { background: rgba(37, 99, 235, 0.3); color: #bfdbfe; }
  .osmp-inspector-title { font-weight: 700; font-size: 13px; color: #0f172a; }
  [data-theme="dark"] .osmp-inspector-title { color: #f8fafc; }
  .osmp-inspector-grid {
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px;
  }
  @media (max-width: 900px) {
    .osmp-inspector-grid { grid-template-columns: 1fr; }
  }
  .osmp-inspector-card {
    padding: 9px 11px; border-radius: 8px;
    border: 1px solid #e2e8f0; background: #ffffff;
  }
  [data-theme="dark"] .osmp-inspector-card {
    border-color: #334155; background: rgba(30, 41, 59, 0.8);
  }
  .osmp-inspector-card.kind-adopt { border-color: #86efac; background: rgba(240, 253, 244, 0.85); }
  .osmp-inspector-card.kind-reject { border-color: #fca5a5; background: rgba(254, 242, 242, 0.85); }
  .osmp-inspector-card.kind-impact { border-color: #fcd34d; background: rgba(255, 251, 235, 0.85); }
  [data-theme="dark"] .osmp-inspector-card.kind-adopt { border-color: #166534; background: rgba(20, 83, 45, 0.25); }
  [data-theme="dark"] .osmp-inspector-card.kind-reject { border-color: #991b1b; background: rgba(127, 29, 29, 0.25); }
  [data-theme="dark"] .osmp-inspector-card.kind-impact { border-color: #92400e; background: rgba(120, 53, 15, 0.25); }
  .osmp-inspector-card-title {
    font-weight: 700; font-size: 11.5px; margin-bottom: 5px; color: #334155;
  }
  [data-theme="dark"] .osmp-inspector-card-title { color: #cbd5e1; }
  .osmp-inspector-card.kind-adopt .osmp-inspector-card-title { color: #166534; }
  .osmp-inspector-card.kind-reject .osmp-inspector-card-title { color: #991b1b; }
  .osmp-inspector-card.kind-impact .osmp-inspector-card-title { color: #92400e; }
  [data-theme="dark"] .osmp-inspector-card.kind-adopt .osmp-inspector-card-title { color: #86efac; }
  [data-theme="dark"] .osmp-inspector-card.kind-reject .osmp-inspector-card-title { color: #fca5a5; }
  [data-theme="dark"] .osmp-inspector-card.kind-impact .osmp-inspector-card-title { color: #fde68a; }
  .osmp-inspector-list { margin: 0; padding-left: 16px; }
  .osmp-inspector-list li { margin-bottom: 3px; word-break: break-word; }
  .osmp-inspector-list li:last-child { margin-bottom: 0; }
  .osmp-inspector-foot {
    display: flex; justify-content: flex-end; margin-top: 9px;
  }
  .osmp-drill-btn {
    display: inline-flex; align-items: center; gap: 4px;
    padding: 4px 10px; border-radius: 6px;
    border: 1px solid #94a3b8; background: #ffffff; color: #1e40af;
    font: 600 11.5px/1.3 sans-serif; cursor: pointer;
  }
  .osmp-drill-btn:hover { background: #eff6ff; border-color: #2563eb; }
  [data-theme="dark"] .osmp-drill-btn { background: #1e293b; border-color: #475569; color: #93c5fd; }
  .osmp-appendix-flash {
    animation: osmp-flash-pulse 1.5s ease;
    outline: 2px solid #2563eb !important;
    outline-offset: 2px;
  }
  @keyframes osmp-flash-pulse {
    0% { background-color: rgba(37, 99, 235, 0.24); }
    65% { background-color: rgba(37, 99, 235, 0.10); }
    100% { background-color: transparent; }
  }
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
  var inspEl = document.getElementById("osmp-inspector-data");
  var INSPECTOR = {};
  if (inspEl) {
    try { INSPECTOR = JSON.parse(inspEl.textContent || "{}") || {}; } catch (_e0) { INSPECTOR = {}; }
  }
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
        if (!String(rec.reason || "").trim()) { missing += 1; return; }
        out.push({ counterexample_id: cid, decision: "waive", reason: String(rec.reason).trim() });
      } else if (action === "fold_as_law") {
        if (!String(rec.law_target || "").trim()) { missing += 1; return; }
        out.push({
          counterexample_id: cid,
          decision: "fold_as_law",
          law_kind: rec.law_kind || "entry_assertion",
          law_target: String(rec.law_target).trim()
        });
      } else {
        var noteList = String(rec.note || "").trim() ? [String(rec.note).trim()] : [];
        out.push({ counterexample_id: cid, decision: "reject", notes: noteList });
      }
    });
    return { rulings: out, missing: missing };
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
    document.querySelectorAll("[data-alg-check-for]").forEach(function (chk) {
      var uid = chk.getAttribute("data-alg-check-for") || "";
      chk.hidden = !state.approved[uid];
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

  function notifyBoardRelayout() {
    try { window.dispatchEvent(new Event("resize")); } catch (_e) {}
    if (window.requestAnimationFrame) {
      window.requestAnimationFrame(function () {
        try { window.dispatchEvent(new Event("resize")); } catch (_e) {}
      });
    }
  }

  function renderInspectorCollapsedPrompt(panelId) {
    if (!panelId) return;
    var host = document.querySelector('.osmp-inspector-drawer[data-inspector-for="' + panelId + '"]');
    if (!host) return;
    host.textContent = "";
    host.classList.remove("is-flash");
    host.classList.add("is-collapsed");
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "osmp-inspector-prompt";
    btn.setAttribute("data-expand-inspector", String(panelId));
    btn.textContent = "点击任一图节点或左侧条目，渐进展开该处的深度判据、边界对比与底层契约下钻 ▾";
    host.appendChild(btn);
    notifyBoardRelayout();
  }

  function renderInspector(panelId, card, flash) {
    if (!panelId || !card) return;
    var host = document.querySelector('.osmp-inspector-drawer[data-inspector-for="' + panelId + '"]');
    if (!host) return;
    host.textContent = "";
    host.classList.remove("is-collapsed");

    var head = document.createElement("div");
    head.className = "osmp-inspector-head";
    if (card.badge) {
      var badge = document.createElement("span");
      badge.className = "osmp-inspector-badge";
      badge.textContent = String(card.badge);
      head.appendChild(badge);
    }
    var titleEl = document.createElement("span");
    titleEl.className = "osmp-inspector-title";
    titleEl.textContent = String(card.title || "");
    head.appendChild(titleEl);
    var closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "osmp-inspector-close";
    closeBtn.setAttribute("data-close-inspector", String(panelId));
    closeBtn.textContent = "收起 ▲";
    head.appendChild(closeBtn);
    host.appendChild(head);

    var grid = document.createElement("div");
    grid.className = "osmp-inspector-grid";
    (card.sections || []).forEach(function (sec) {
      if (!sec) return;
      var cardEl = document.createElement("div");
      cardEl.className = "osmp-inspector-card" + (sec.kind ? (" kind-" + String(sec.kind)) : "");
      var ct = document.createElement("div");
      ct.className = "osmp-inspector-card-title";
      ct.textContent = String(sec.label || "");
      cardEl.appendChild(ct);
      var ul = document.createElement("ul");
      ul.className = "osmp-inspector-list";
      (sec.items || []).forEach(function (it) {
        var li = document.createElement("li");
        li.textContent = String(it || "");
        ul.appendChild(li);
      });
      cardEl.appendChild(ul);
      grid.appendChild(cardEl);
    });
    host.appendChild(grid);

    if (card.drill_anchor) {
      var foot = document.createElement("div");
      foot.className = "osmp-inspector-foot";
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "osmp-drill-btn";
      btn.setAttribute("data-drill-appendix", String(card.drill_anchor));
      btn.textContent = String(card.drill_label || "下钻查看关联契约明细") + " ↳";
      foot.appendChild(btn);
      host.appendChild(foot);
    }

    if (flash !== false) {
      host.classList.remove("is-flash");
      void host.offsetWidth;
      host.classList.add("is-flash");
      window.setTimeout(function () { host.classList.remove("is-flash"); }, 650);
    }
    notifyBoardRelayout();
  }

  function updatePanelInspector(panelId, opts) {
    var entry = INSPECTOR[panelId];
    if (!entry) return;
    var cards = entry.cards || {};
    var key = "";
    if (opts && opts.key && cards[opts.key]) {
      key = opts.key;
    } else if (opts && opts.nodeId && entry.by_node && entry.by_node[opts.nodeId]) {
      key = entry.by_node[opts.nodeId];
    } else if (opts && opts.adrUid && entry.by_adr && entry.by_adr[opts.adrUid]) {
      key = entry.by_adr[opts.adrUid];
    } else if (opts && typeof opts.stepIdx === "number" && entry.by_step && entry.by_step[opts.stepIdx]) {
      key = entry.by_step[opts.stepIdx];
    } else {
      key = entry.default_key || "";
    }
    if (key && cards[key]) {
      renderInspector(panelId, cards[key], !(opts && opts.silent));
    }
  }

  function drillToAppendix(anchorId) {
    if (!anchorId) return;
    var appendix = document.getElementById("osmp-contract-appendix");
    if (appendix) appendix.open = true;
    var target = document.getElementById(anchorId);
    if (target) {
      if (target.scrollIntoView) target.scrollIntoView({ behavior: "smooth", block: "center" });
      target.classList.remove("osmp-appendix-flash");
      void target.offsetWidth;
      target.classList.add("osmp-appendix-flash");
      window.setTimeout(function () { target.classList.remove("osmp-appendix-flash"); }, 1550);
    } else if (appendix && appendix.scrollIntoView) {
      appendix.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function activateAlgPanel(pid) {
    if (!pid) return;
    var tabs = document.querySelectorAll("[data-alg-target]");
    if (!tabs.length) return;
    var seenPanels = {};
    tabs.forEach(function (tab) {
      var targetId = tab.getAttribute("data-alg-target") || "";
      var isTarget = targetId === pid;
      tab.classList.toggle("is-active", isTarget);
      tab.setAttribute("aria-selected", isTarget ? "true" : "false");
      if (targetId && !seenPanels[targetId]) {
        seenPanels[targetId] = true;
        var sec = document.getElementById(targetId);
        if (sec) sec.classList.toggle("osmp-alg-folded", !isTarget);
      }
    });
    notifyBoardRelayout();
  }

  function spotlightDiagram(diagId, nodeIds) {
    if (!diagId) return;
    var block = document.getElementById(diagId);
    if (!block) return;
    var preview = block.querySelector(".diagram-preview") || block;
    var targets = (nodeIds || []).filter(Boolean);
    preview.querySelectorAll(".reader-highlight").forEach(function (el) {
      el.classList.remove("reader-highlight");
    });
    if (!targets.length) {
      preview.classList.remove("focusing");
      return;
    }
    preview.classList.add("focusing");
    targets.forEach(function (nid) {
      preview.querySelectorAll('[data-node-id="' + nid + '"]').forEach(function (el) {
        el.classList.add("reader-highlight");
      });
    });
    preview.querySelectorAll("[data-edge-id]").forEach(function (edgeEl) {
      var ef = edgeEl.getAttribute("data-from") || edgeEl.getAttribute("data-edge-from") || "";
      var et = edgeEl.getAttribute("data-to") || edgeEl.getAttribute("data-edge-to") || "";
      var eid = edgeEl.getAttribute("data-edge-id") || "";
      var hit = (ef && targets.indexOf(ef) >= 0) || (et && targets.indexOf(et) >= 0);
      if (!hit && eid && targets.some(function (nid) { return eid.indexOf(nid) >= 0; })) {
        hit = true;
      }
      if (!hit && !ef && !et) {
        var aria = edgeEl.getAttribute("aria-label") || "";
        var firstNode = preview.querySelector('[data-node-id="' + targets[0] + '"]');
        var nLbl = firstNode ? (firstNode.getAttribute("data-node-label") || "") : "";
        if (nLbl && aria.indexOf(nLbl) >= 0) hit = true;
      }
      if (hit) edgeEl.classList.add("reader-highlight");
    });
  }

  function activateAdr(uid, opts) {
    if (!uid) return;
    var sec = document.getElementById("panel-tradeoffs-impact");
    if (!sec) return;
    var slots = sec.querySelectorAll(".osmp-adr-fig-slot[data-adr-fig]");
    var activeSlot = null;
    slots.forEach(function (slot) {
      var match = slot.getAttribute("data-adr-fig") === uid;
      slot.hidden = !match;
      if (match) activeSlot = slot;
    });
    var rows = sec.querySelectorAll("tr.osmp-tradeoff-row[data-unit-id]");
    var rowIdx = -1;
    rows.forEach(function (tr, i) {
      var match = tr.getAttribute("data-unit-id") === uid;
      tr.classList.toggle("is-adr-active", match);
      var ind = tr.querySelector(".osmp-adr-indicator");
      if (ind) ind.textContent = match ? "正在检视 ▾" : "查看分叉图 ▸";
      if (match) rowIdx = i;
    });
    var trMeta = INSPECTOR[sec.id] || {};
    var stepIdx = (trMeta.adr_step_idx && typeof trMeta.adr_step_idx[uid] === "number")
      ? trMeta.adr_step_idx[uid]
      : rowIdx;
    var keepCollapsed = !!(opts && opts.keepCollapsed);
    var list = sec.querySelector("ol.steps");
    if (list && stepIdx >= 0) {
      var items = list.querySelectorAll(":scope > li");
      items.forEach(function (item, idx) {
        item.classList.toggle("is-step-open", !keepCollapsed && idx === stepIdx);
      });
    }
    var focusNode = (opts && opts.nodeId) || "";
    if (activeSlot) {
      var blk = activeSlot.querySelector(".block-diagram");
      if (blk) {
        if (!focusNode && trMeta.adr_q_node) focusNode = trMeta.adr_q_node[uid] || "";
        if (focusNode) spotlightDiagram(blk.id, [focusNode]);
      }
    }
    if (!keepCollapsed) {
      updatePanelInspector(sec.id, { adrUid: uid, silent: !!(opts && opts.silent) });
    }
    notifyBoardRelayout();
  }

  function openStepInPanel(li, highlight) {
    if (!li) return;
    var list = li.closest("ol.steps");
    var stepIdx = -1;
    if (list) {
      var allLis = list.querySelectorAll(":scope > li");
      allLis.forEach(function (item, i) {
        var isCur = item === li;
        item.classList.toggle("is-step-open", isCur);
        if (isCur) stepIdx = i;
      });
    }
    var hostPanel = li.closest("section.panel");
    if (hostPanel && hostPanel.id === "panel-tradeoffs-impact" && stepIdx >= 0) {
      var trEntry = INSPECTOR[hostPanel.id] || {};
      var stepAdrUid = (trEntry.step_to_adr && trEntry.step_to_adr[stepIdx]) || "";
      if (stepAdrUid) {
        activateAdr(stepAdrUid, { silent: false });
        return;
      }
    }
    var focusIds = [];
    if (highlight !== false) {
      var lnk = li.querySelector("[data-diagram-link]");
      if (lnk) {
        var diagId = lnk.getAttribute("data-diagram-link") || "";
        var h = String(lnk.getAttribute("data-diagram-hash") || "");
        var m = /focus=([^&]+)/.exec(h);
        focusIds = m ? m[1].split(",").map(function (s) { return s.trim(); }) : [];
        spotlightDiagram(diagId, focusIds);
      }
    }
    if (hostPanel && hostPanel.id) {
      updatePanelInspector(hostPanel.id, {
        nodeId: focusIds.length ? focusIds[0] : "",
        stepIdx: stepIdx,
        silent: false
      });
    }
  }

  function focusForkNodeInPanel(hostPanel, forkNodeId) {
    if (!hostPanel || !forkNodeId) return;
    var matchedLi = null;
    hostPanel.querySelectorAll("ol.steps > li").forEach(function (li) {
      var lnk = li.querySelector("[data-diagram-link]");
      if (!lnk) return;
      var h = String(lnk.getAttribute("data-diagram-hash") || "");
      var m = /focus=([^&]+)/.exec(h);
      if (m && m[1].split(",").indexOf(forkNodeId) >= 0 && !matchedLi) {
        matchedLi = li;
      }
    });
    if (matchedLi) {
      openStepInPanel(matchedLi, true);
    } else {
      var block = hostPanel.querySelector(".block-diagram");
      if (block) spotlightDiagram(block.id, [forkNodeId]);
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
      if (target.matches("section.panel") && target.classList.contains("osmp-alg-folded")) {
        activateAlgPanel(target.id);
      }
      target.classList.add("osmp-focused");
      if (target.matches("tr.osmp-tradeoff-row[data-unit-id]")) {
        activateAdr(uid, { nodeId: target.getAttribute("data-fork-node") || "", silent: false });
      } else if (target.matches("tr[data-fork-node]")) {
        focusForkNodeInPanel(target.closest("section.panel"), target.getAttribute("data-fork-node"));
      }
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
    var expandBtn = t.closest && t.closest("[data-expand-inspector]");
    if (expandBtn) {
      var expandPid = expandBtn.getAttribute("data-expand-inspector") || "";
      var activeRow = expandPid === "panel-tradeoffs-impact"
        ? document.querySelector("#panel-tradeoffs-impact tr.osmp-tradeoff-row.is-adr-active[data-unit-id]")
        : null;
      updatePanelInspector(
        expandPid,
        activeRow ? { adrUid: activeRow.getAttribute("data-unit-id") || "", silent: false } : { silent: false }
      );
      return;
    }
    var closeBtn = t.closest && t.closest("[data-close-inspector]");
    if (closeBtn) {
      var closePid = closeBtn.getAttribute("data-close-inspector") || "";
      var closeSec = closePid ? document.getElementById(closePid) : null;
      if (closeSec) {
        closeSec.querySelectorAll("ol.osmp-progressive-steps > li.is-step-open").forEach(function (item) {
          item.classList.remove("is-step-open");
        });
      }
      renderInspectorCollapsedPrompt(closePid);
      return;
    }
    var drillBtn = t.closest && t.closest("[data-drill-appendix]");
    if (drillBtn) {
      drillToAppendix(drillBtn.getAttribute("data-drill-appendix") || "");
      return;
    }
    var algTab = t.closest && t.closest("[data-alg-target]");
    if (algTab) {
      var targetPid = algTab.getAttribute("data-alg-target") || "";
      activateAlgPanel(targetPid);
      var targetSec = document.getElementById(targetPid);
      if (targetSec && targetSec.scrollIntoView) targetSec.scrollIntoView({ behavior: "smooth", block: "nearest" });
      return;
    }
    var foldedHeader = t.closest && t.closest("section.panel.osmp-alg-folded > header");
    if (foldedHeader && !(t.closest && t.closest(".osmp-unit-dock, button, input, label"))) {
      var foldedSec = foldedHeader.closest("section.panel");
      if (foldedSec && foldedSec.id) activateAlgPanel(foldedSec.id);
      return;
    }
    var stepLi = t.closest && t.closest("ol.osmp-progressive-steps > li");
    if (stepLi) {
      if (t.closest && t.closest("a.diagram-link")) ev.preventDefault();
      var stepHost = stepLi.closest("section.panel");
      var stepDrawer = stepHost && stepHost.id
        ? document.querySelector('.osmp-inspector-drawer[data-inspector-for="' + stepHost.id + '"]')
        : null;
      if (stepLi.classList.contains("is-step-open") && stepDrawer && !stepDrawer.classList.contains("is-collapsed")) {
        stepLi.classList.remove("is-step-open");
        renderInspectorCollapsedPrompt(stepHost.id);
        return;
      }
      openStepInPanel(stepLi, true);
      return;
    }
    var svgNode = t.closest && t.closest(".block-diagram [data-node-id]");
    if (svgNode) {
      var hostBlock = svgNode.closest(".block-diagram");
      var hostPanel = svgNode.closest("section.panel");
      var clickedNid = svgNode.getAttribute("data-node-id") || "";
      if (hostBlock && hostPanel && clickedNid) {
        var diagId = hostBlock.id;
        if (hostPanel.id === "panel-tradeoffs-impact") {
          var adrSlot = hostBlock.closest(".osmp-adr-fig-slot[data-adr-fig]");
          if (adrSlot) {
            activateAdr(adrSlot.getAttribute("data-adr-fig") || "", { nodeId: clickedNid, silent: false });
          } else {
            spotlightDiagram(diagId, [clickedNid]);
            updatePanelInspector(hostPanel.id, { nodeId: clickedNid, silent: false });
          }
          return;
        }
        var matchedLi = null;
        hostPanel.querySelectorAll("ol.steps > li").forEach(function (li) {
          var lnk = li.querySelector("[data-diagram-link]");
          if (!lnk || lnk.getAttribute("data-diagram-link") !== diagId) return;
          var h = String(lnk.getAttribute("data-diagram-hash") || "");
          var m = /focus=([^&]+)/.exec(h);
          if (m && m[1].split(",").indexOf(clickedNid) >= 0 && !matchedLi) {
            matchedLi = li;
          }
        });
        if (matchedLi) {
          if (hostPanel.classList.contains("osmp-alg-folded")) activateAlgPanel(hostPanel.id);
          openStepInPanel(matchedLi, true);
          if (matchedLi.scrollIntoView) matchedLi.scrollIntoView({ behavior: "smooth", block: "nearest" });
        } else {
          spotlightDiagram(diagId, [clickedNid]);
        }
        updatePanelInspector(hostPanel.id, { nodeId: clickedNid, silent: false });
      }
      return;
    }
    var trRow = t.closest && t.closest("tr.osmp-tradeoff-row[data-unit-id]");
    if (trRow && !(t.closest && t.closest(".osmp-unit-dock, button, input, label"))) {
      activateAdr(trRow.getAttribute("data-unit-id") || "", {
        nodeId: trRow.getAttribute("data-fork-node") || "",
        silent: false
      });
      return;
    }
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
        if (ot.open) ot.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
      return;
    }
    if (t.id === "osmp-copy-cmd") {
      var pre = document.getElementById("osmp-sign-cmd-preview");
      if (pre) copyWithFallback(pre.textContent || "");
    }
  });

  document.addEventListener("keydown", function (ev) {
    var tag = (ev.target && ev.target.tagName || "").toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
      if ((ev.metaKey || ev.ctrlKey) && ev.key === "Enter") { ev.preventDefault(); handlePrimaryAction(); }
      return;
    }
    if (ev.key === "j" || ev.key === "J") { ev.preventDefault(); focusPanelByIndex(state.focusIdx + 1); }
    else if (ev.key === "k" || ev.key === "K") { ev.preventDefault(); focusPanelByIndex(state.focusIdx - 1); }
    else if (ev.key === " ") {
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
  document.querySelectorAll(".osmp-inspector-drawer[data-inspector-for]").forEach(function (el) {
    var pid = el.getAttribute("data-inspector-for") || "";
    if (pid) renderInspectorCollapsedPrompt(pid);
  });
  var firstAdrSlot = document.querySelector("#panel-tradeoffs-impact .osmp-adr-fig-slot[data-adr-fig]");
  if (firstAdrSlot) {
    activateAdr(firstAdrSlot.getAttribute("data-adr-fig") || "", { silent: true, keepCollapsed: true });
  }
  updateUI();
  pollLiveStatus();
})();
</script>
"""


def _render_stage_b_controls_html(ce: dict) -> str:
    cid = str(ce["id"])
    ecid = _esc(cid)
    return (
        f'<div class="osmp-stage-b-box" data-ruling-box="{ecid}">'
        f'<div class="osmp-ruling-choices">'
        f'<label><input type="radio" name="ruling-{ecid}" value="reject" data-ce-id="{ecid}" data-field="action"> <span>reject（拒绝并返工）</span></label>'
        f'<label><input type="radio" name="ruling-{ecid}" value="waive" data-ce-id="{ecid}" data-field="action"> <span>waive（豁免，需填理由）</span></label>'
        f'<label><input type="radio" name="ruling-{ecid}" value="fold_as_law" data-ce-id="{ecid}" data-field="action"> <span>fold_as_law（内化为铁律）</span></label>'
        f'</div>'
        f'<div class="osmp-ruling-extra">'
        f'<input type="text" placeholder="waive 必填理由" data-ce-id="{ecid}" data-field="reason" aria-label="waive 理由">'
        f'<select data-ce-id="{ecid}" data-field="law_kind" aria-label="law_kind">'
        f'<option value="type_or_visibility">type_or_visibility</option>'
        f'<option value="entry_assertion">entry_assertion</option>'
        f'<option value="topology_rule">topology_rule</option>'
        f'</select>'
        f'<input type="text" placeholder="law_target（文件路径或符号）" data-ce-id="{ecid}" data-field="law_target" aria-label="law_target">'
        f'<input type="text" placeholder="reject 原位批注（notes[]）" data-ce-id="{ecid}" data-field="note" data-note-ce="{ecid}" aria-label="反例批注">'
        f'</div>'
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


def _render_tradeoffs_panel_body(
    rows: list[dict],
    expected_unit_ids: set[str],
    fork_map: dict[str, str] | None = None,
    first_adr_uid: str = "",
) -> str:
    body_rows: list[str] = []
    bound_uids: set[str] = set()
    fmap = fork_map or {}
    ordered_rows = sorted(
        [r for r in rows if isinstance(r, dict)],
        key=lambda item: (0 if item.get("high_risk") else 1),
    )
    active_uid = first_adr_uid or (str(ordered_rows[0].get("unit_id") or "") if ordered_rows else "")
    for idx, row in enumerate(ordered_rows):
        uid = str(row.get("unit_id") or "")
        is_review_unit = bool(uid and uid in expected_unit_ids and uid not in bound_uids)
        if is_review_unit:
            bound_uids.add(uid)
        safe_id = plan_ir.safe_archify_id(uid or row.get("adr_id") or "tradeoff")
        is_active = bool(uid and uid == active_uid) or (not active_uid and idx == 0)
        row_cls = "osmp-tradeoff-row is-adr-active" if is_active else "osmp-tradeoff-row"
        tr_attr = f' data-unit-id="{_esc(uid)}"' if is_review_unit else ""
        fork_nid = fmap.get(uid, "")
        if fork_nid:
            tr_attr += f' data-fork-node="{_esc(fork_nid)}"'
        risk_badge = '<span class="op-remove">高风险</span> ' if row.get("high_risk") else ""
        raw_topic = plan_ir.strip_coding_noise(_sanitize_display_text(row.get("topic") or row.get("adr_id") or "-"))
        topic = _esc_disp(raw_topic.strip() or str(row.get("adr_id") or "-"))
        ind_text = "正在检视 ▾" if is_active else "查看分叉图 ▸"
        if is_review_unit:
            euid = _esc(uid)
            action_cell = (
                f'<div class="osmp-unit-dock">'
                f'<label class="osmp-unit-toggle"><input type="checkbox" data-unit-id="{euid}"><span>已确认</span></label>'
                f'<button type="button" class="osmp-note-btn" data-note-unit="{euid}">[C 批注]</button>'
                f'</div>'
                f'<div class="osmp-unit-notes" data-notes-for="{euid}"></div>'
            )
        else:
            action_cell = '<span>参考项</span>'
        body_rows.append(
            f'<tr id="row-{safe_id}" class="{row_cls}"{tr_attr}>'
            f'<td>{risk_badge}{topic}</td>'
            f'<td><span class="osmp-adr-indicator">{ind_text}</span></td>'
            f'<td>{action_cell}</td>'
            f'</tr>'
        )
    if not body_rows:
        body_rows.append(
            '<tr class="osmp-tradeoff-row"><td colspan="3">当前计划未声明额外方案取舍项。</td></tr>'
        )
    return (
        '<div class="osmp-tradeoffs-strip">'
        '<div class="table-scroll">'
        '<table class="osmp-tradeoffs-table">'
        '<thead><tr>'
        '<th>决策议题</th><th>分叉图切换</th><th>拍板确认</th>'
        '</tr></thead>'
        f'<tbody>{"".join(body_rows)}</tbody>'
        '</table>'
        '</div>'
        '</div>'
    )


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


def _find_panel_body_span(doc: str, section_start: int, section_end: int) -> tuple[int, int] | None:
    open_re = re.compile(r'<div\b[^>]*\bclass="[^"]*\bpanel-body\b[^"]*"[^>]*>', re.IGNORECASE)
    m = open_re.search(doc, section_start, section_end)
    if not m:
        return None
    div_re = re.compile(r"<(/?)div\b[^>]*>", re.IGNORECASE)
    depth = 1
    for dm in div_re.finditer(doc, m.end(), section_end):
        if dm.group(1) == "/":
            depth -= 1
            if depth == 0:
                return m.start(), dm.end()
        else:
            depth += 1
    return None


def _append_html_class(open_tag: str, cls_name: str) -> str:
    cls_m = re.search(r'\bclass="([^"]*)"', open_tag)
    if cls_m:
        existing = cls_m.group(1)
        if cls_name in existing.split():
            return open_tag
        return open_tag[: cls_m.start(1)] + f"{existing} {cls_name}" + open_tag[cls_m.end(1) :]
    return open_tag[:-1] + f' class="{cls_name}">'


_DIV_TOKEN_RE = re.compile(r"<(/?)div\b[^>]*>", re.IGNORECASE)


def _find_matching_div_end(doc: str, div_start: int) -> int:
    depth = 0
    for m in _DIV_TOKEN_RE.finditer(doc, div_start):
        if m.group(1):
            depth -= 1
            if depth == 0:
                return m.end()
        else:
            depth += 1
    return -1


def _build_alg_switcher_html(act3_meta: list[dict], active_pid: str = "") -> str:
    if len(act3_meta) < 2:
        return ""
    buttons: list[str] = []
    chosen_active = active_pid or str(act3_meta[0].get("panel_id") or "")
    for item in act3_meta:
        pid = str(item.get("panel_id") or "")
        uid = str(item.get("unit_id") or "")
        epid = _esc(pid)
        title = _esc_disp(
            plan_ir._compact_node_phrase(item.get("title") or "核心裁决机制", max_chars=14, is_question=False)
            or "核心裁决机制"
        )
        badge = _esc(str(item.get("badge") or "[判定分叉图]"))
        is_active = pid == chosen_active
        cls = "osmp-alg-tab is-active" if is_active else "osmp-alg-tab"
        aria = "true" if is_active else "false"
        chk_html = f'<span class="osmp-alg-check" data-alg-check-for="{_esc(uid)}" hidden>✓</span>' if uid else ""
        buttons.append(
            f'<button type="button" role="tab" class="{cls}" aria-selected="{aria}" '
            f'data-alg-target="{epid}">'
            f'<span>{title}</span><span class="osmp-alg-badge">{badge}</span>{chk_html}'
            f'</button>'
        )
    return f'<div class="osmp-alg-switcher" role="tablist" aria-label="核心机制切换">{"".join(buttons)}</div>'


def _clean_inspector_text(val, fallback: str = "") -> str:
    s = plan_ir.strip_coding_noise(_sanitize_display_text(val))
    s = " ".join(s.split()).strip()
    return s or fallback


def _build_inspector_data(
    norm: dict,
    proj: dict,
    brief: dict,
    units: list[dict],
    view_extras: dict,
) -> dict:
    """从唯一真源 plan.json 程序化构建第二、三、四幕结构化三栏机理穿透字典。"""
    inspector: dict[str, dict] = {}
    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    mod_by_id = {
        str(m["id"]): m
        for m in (arch.get("modules") or [])
        if isinstance(m, dict) and str(m.get("id") or "").strip()
    }
    edges = [e for e in (arch.get("edges") or []) if isinstance(e, dict)]
    ownerships = [s for s in (arch.get("state_ownership") or []) if isinstance(s, dict)]

    # --- 第二幕：架构模块节点穿透卡 ---
    arch_pid = str(view_extras.get("arch_pid") or "")
    arch_node_to_mod = view_extras.get("arch_node_to_mod") or {}
    arch_step_nodes = list(view_extras.get("arch_step_nodes") or [])
    if arch_pid and arch_node_to_mod:
        cards: dict[str, dict] = {}
        by_node: dict[str, str] = {}
        for safe_nid, raw_mid in arch_node_to_mod.items():
            mod = mod_by_id.get(raw_mid) or {}
            op_val = str(mod.get("op") or "keep")
            op_label = _OP_ZH_LABELS.get(op_val, "关联参照")
            role_txt = _clean_inspector_text(mod.get("role"), f"承担 {raw_mid} 核心职责")

            owned_lines: list[str] = []
            for st in ownerships:
                if str(st.get("owner_module") or "") != raw_mid:
                    continue
                kind_zh = "派生投影" if str(st.get("kind")) == "projection" else "唯一真源"
                st_desc = _clean_inspector_text(st.get("id"), "核心状态")
                inv_by = _clean_inspector_text(st.get("invalidated_by"))
                reb_by = _clean_inspector_text(st.get("rebuilt_by"))
                extra_bits = []
                if inv_by:
                    extra_bits.append(f"失效：{inv_by}")
                if reb_by:
                    extra_bits.append(f"重建：{reb_by}")
                suffix = f"（{'；'.join(extra_bits)}）" if extra_bits else ""
                owned_lines.append(f"[{kind_zh}] {st_desc}{suffix}")
            changed_ports = [
                p for p in (mod.get("ports") or [])
                if isinstance(p, dict) and p.get("op", "keep") != "keep"
            ]
            for port in changed_ports[:4]:
                p_op_zh = _OP_ZH_LABELS.get(str(port.get("op") or "modify"), "调整")
                p_name = _clean_inspector_text(port.get("name"), "关键接口")
                brk = "（破坏性变更）" if port.get("breaking") else ""
                owned_lines.append(f"接口{p_op_zh}：{p_name}{brk}")
            if not owned_lines:
                owned_lines.append("当前模块未新增或变更权威状态主权，主要承担既有职责边界。")

            dep_lines: list[str] = []
            for edge in edges:
                fr = str(edge.get("from") or "")
                to = str(edge.get("to") or "")
                if fr != raw_mid and to != raw_mid:
                    continue
                peer = to if fr == raw_mid else fr
                direction = "下游调用" if fr == raw_mid else "上游依赖"
                reason = _clean_inspector_text(edge.get("reason") or edge.get("contract"), "既定协作契约")
                dep_lines.append(f"{direction} {peer}：{reason}")
            if not dep_lines:
                dep_lines.append("当前子图内无新增跨模块显式契约边。")

            card_key = f"mod:{raw_mid}"
            cards[card_key] = {
                "act": "act-2",
                "badge": op_label,
                "title": f"{raw_mid} · {_clean_inspector_text(mod.get('role'), raw_mid)[:32]}",
                "drill_anchor": f"appendix-mod-{plan_ir.safe_archify_id(raw_mid)}",
                "drill_label": "下钻查看底层端口契约",
                "sections": [
                    {"label": "变更定位", "kind": "neutral", "items": [f"操作类型：{op_label}", role_txt]},
                    {"label": "接口与状态主权", "kind": "guard", "items": owned_lines},
                    {"label": "上下游依赖边界", "kind": "impact", "items": dep_lines[:5]},
                ],
            }
            by_node[safe_nid] = card_key

        by_step = [by_node.get(nid, "") for nid in arch_step_nodes]
        default_key = next((k for k in by_step if k), next(iter(cards.keys()), ""))
        inspector[arch_pid] = {
            "default_key": default_key,
            "cards": cards,
            "by_node": by_node,
            "by_step": by_step,
        }

    # --- 第三幕：核心算法 / 状态机节点穿透卡 ---
    core_logic = norm.get("core_logic") if isinstance(norm.get("core_logic"), dict) else {}
    seq_by_id = {
        str(s["id"]): s
        for s in (core_logic.get("sequences") or [])
        if isinstance(s, dict) and str(s.get("id") or "").strip()
    }
    sm_by_id = {
        str(s["id"]): s
        for s in (core_logic.get("state_machines") or [])
        if isinstance(s, dict) and str(s.get("id") or "").strip()
    }
    eq_zh_map = {
        "behavioral_change": "行为演进变更（非纯等价重构）",
        "strict_equivalent": "严格等价重构",
        "backward_compatible": "向后兼容演进",
    }

    for pid, meta in (view_extras.get("alg_node_meta") or {}).items():
        alg = meta.get("alg") if isinstance(meta.get("alg"), dict) else {}
        d_type = str(meta.get("d_type") or "workflow")
        node_meta = meta.get("node_meta") if isinstance(meta.get("node_meta"), dict) else {}
        dref = str(alg.get("diagram_ref") or alg.get("id") or "")
        step_targets = list(meta.get("step_targets") or [])
        cards = {}
        by_node = {}

        if dref in seq_by_id:
            seq = seq_by_id[dref]
            fork = seq.get("fork") if isinstance(seq.get("fork"), dict) else {}
            prefix_items = [
                _clean_inspector_text(p.get("action"))
                for p in (seq.get("shared_prefix") or [])
                if isinstance(p, dict) and _clean_inspector_text(p.get("action"))
            ] or [_clean_inspector_text(alg.get("preconditions"), "接收计划输入并核验前置边界条件")]
            branch_before = [
                _clean_inspector_text(b.get("action")) + (f"（{_clean_inspector_text(b.get('note'))}）" if _clean_inspector_text(b.get("note")) else "")
                for b in (fork.get("branch_before") or [])
                if isinstance(b, dict) and _clean_inspector_text(b.get("action"))
            ]
            branch_after = [
                _clean_inspector_text(b.get("action")) + (f"（{_clean_inspector_text(b.get('note'))}）" if _clean_inspector_text(b.get("note")) else "")
                for b in (fork.get("branch_after") or [])
                if isinstance(b, dict) and _clean_inspector_text(b.get("action"))
            ]
            guard_before = _clean_inspector_text(fork.get("guard_before"))
            guard_after = _clean_inspector_text(fork.get("guard_after"))
            compare_items: list[str] = []
            if guard_before or branch_before:
                compare_items.append(f"[旧路径痛点] {guard_before or '；'.join(branch_before)}")
            if branch_before and guard_before:
                compare_items.append(f"[旧路径动作] {'；'.join(branch_before)}")
            if guard_after or branch_after:
                compare_items.append(f"[新机制判据] {guard_after or '按新分层规则执行'}")
            for ba in branch_after:
                compare_items.append(f"[新机制动作] {ba}")
            if not compare_items:
                compare_items = [_clean_inspector_text(m) for m in (alg.get("core_mechanics") or []) if _clean_inspector_text(m)]

            suffix_items = [
                _clean_inspector_text(s.get("action"))
                for s in (seq.get("shared_suffix") or [])
                if isinstance(s, dict) and _clean_inspector_text(s.get("action"))
            ]
            inv_items: list[str] = []
            merge_pt = _clean_inspector_text(fork.get("merge_point"))
            if merge_pt:
                inv_items.append(f"收敛目标：{merge_pt}")
            if suffix_items:
                inv_items.append(f"统一收口：{'；'.join(suffix_items)}")
            alg_inv = _clean_inspector_text(alg.get("invariants"))
            if alg_inv and alg_inv not in "；".join(inv_items):
                inv_items.append(f"守恒不变量：{alg_inv}")
            eq_raw = str(fork.get("equivalence") or "").strip()
            if eq_raw:
                inv_items.append(f"语义等价性：{eq_zh_map.get(eq_raw, _clean_inspector_text(eq_raw))}")
            if not inv_items:
                inv_items.append("失败时不改写既有产物，保持边界闭合与零副作用。")

            drill_anchor = f"appendix-logic-{plan_ir.safe_archify_id(dref)}"
            role_titles = {
                "entry": ("入口前提", "输入与触发前提"),
                "decision_gate": ("核心分叉", _clean_inspector_text(fork.get("divergence_point"), "关键分叉判据")),
                "new_act_1": ("新主路径", _clean_inspector_text(branch_after[0] if branch_after else alg.get("title"), "新机制主动作")),
                "new_act_2": ("协同动作", _clean_inspector_text(branch_after[1] if len(branch_after) > 1 else alg.get("title"), "协同校验动作")),
                "invariant_goal": ("守恒收口", merge_pt or "契约守恒收口"),
                "blocked_legacy": ("已淘汰旧路径", _clean_inspector_text(branch_before[0] if branch_before else "阻断旧路径违例")),
            }
            node_to_role = node_meta.get("node_to_role") or {}
            for nid, role_key in node_to_role.items():
                badge, n_title = role_titles.get(role_key, ("核心节点", _clean_inspector_text(alg.get("title"), "核心机制")))
                ck = f"seq:{nid}"
                cards[ck] = {
                    "act": "act-3",
                    "badge": badge,
                    "title": n_title,
                    "drill_anchor": drill_anchor,
                    "drill_label": "下钻查看底层三态与分叉原表",
                    "sections": [
                        {"label": "输入与触发条件", "kind": "neutral", "items": prefix_items},
                        {"label": "核心判据与分支对比", "kind": "reject" if role_key == "blocked_legacy" else "adopt", "items": compare_items},
                        {"label": "失败兜底与守恒不变量", "kind": "impact", "items": inv_items},
                    ],
                }
                by_node[nid] = ck
        elif dref in sm_by_id:
            sm = sm_by_id[dref]
            all_trs = [t for t in (sm.get("transitions") or []) if isinstance(t, dict)]
            active_trs = [t for t in all_trs if t.get("op") != "keep"] or all_trs
            sm_invs = [_clean_inspector_text(x) for x in (sm.get("invariants") or []) if _clean_inspector_text(x)]
            drill_anchor = f"appendix-logic-{plan_ir.safe_archify_id(dref)}"
            node_to_raw_state = node_meta.get("node_to_raw_state") or {}
            for nid, raw_st in node_to_raw_state.items():
                rel_trs = [
                    t for t in active_trs
                    if str(t.get("from_state") or "") == raw_st or str(t.get("to_state") or "") == raw_st
                ] or active_trs[:2]
                in_items: list[str] = []
                guard_items: list[str] = []
                fb_items: list[str] = []
                for tr in rel_trs[:3]:
                    ev = _clean_inspector_text(tr.get("event"), "关键事件")
                    fr_s = _clean_inspector_text(tr.get("from_state"), "")
                    to_s = _clean_inspector_text(tr.get("to_state"), "")
                    in_items.append(f"触发：{ev}（{fr_s} -> {to_s}）")
                    gd = _clean_inspector_text(tr.get("guard"))
                    ac = _clean_inspector_text(tr.get("action"))
                    if gd:
                        guard_items.append(f"[转移守卫] {gd}")
                    if ac:
                        guard_items.append(f"[执行动作] {ac}")
                    fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
                    if _clean_inspector_text(fp.get("disk")):
                        fb_items.append(f"磁盘：{ _clean_inspector_text(fp.get('disk')) }")
                    if _clean_inspector_text(fp.get("memory")):
                        fb_items.append(f"内存：{ _clean_inspector_text(fp.get('memory')) }")
                    if _clean_inspector_text(fp.get("retry")):
                        fb_items.append(f"重试：{ _clean_inspector_text(fp.get('retry')) }")
                for inv in sm_invs:
                    fb_items.append(f"守恒不变量：{inv}")
                ck = f"sm:{nid}"
                st_human = plan_ir._humanize_state_label(raw_st, active_trs, limit=16) if hasattr(plan_ir, "_humanize_state_label") else raw_st
                cards[ck] = {
                    "act": "act-3",
                    "badge": "状态节点" if d_type == "lifecycle" else "状态转移",
                    "title": f"{st_human} · {_clean_inspector_text(sm.get('title'), '状态机生命周期')}",
                    "drill_anchor": drill_anchor,
                    "drill_label": "下钻查看底层三态与分叉原表",
                    "sections": [
                        {"label": "输入与触发条件", "kind": "neutral", "items": in_items or ["进入受控状态生命周期"]},
                        {"label": "守卫条件与执行动作", "kind": "adopt", "items": guard_items or ["核验守卫后原子完成状态转移"]},
                        {"label": "失败兜底与守恒不变量", "kind": "impact", "items": fb_items or ["异常路径零脏残留并支持幂等重试"]},
                    ],
                }
                by_node[nid] = ck
        else:
            pre_txt = _clean_inspector_text(alg.get("preconditions"), "接收变更输入并核验前置边界条件")
            mechs_txt = [_clean_inspector_text(m) for m in (alg.get("core_mechanics") or []) if _clean_inspector_text(m)] or ["执行核心裁决机制"]
            inv_txt = _clean_inspector_text(alg.get("invariants"), "保持边界闭合与零副作用")
            default_ck = f"alg:{pid}"
            cards[default_ck] = {
                "act": "act-3",
                "badge": "核心算法",
                "title": _clean_inspector_text(alg.get("title"), "核心机制"),
                "drill_anchor": "osmp-contract-appendix",
                "drill_label": "下钻查看底层三态与分叉原表",
                "sections": [
                    {"label": "输入与触发条件", "kind": "neutral", "items": [pre_txt]},
                    {"label": "核心判据与分支动作", "kind": "adopt", "items": mechs_txt},
                    {"label": "失败兜底与守恒不变量", "kind": "impact", "items": [inv_txt]},
                ],
            }
            for nid in (node_meta.get("node_to_role") or {}).keys():
                by_node[nid] = default_ck

        by_step = [by_node.get(nid, "") for nid in step_targets]
        default_key = next((k for k in by_step if k), next(iter(cards.keys()), ""))
        if cards:
            inspector[pid] = {
                "default_key": default_key,
                "cards": cards,
                "by_node": by_node,
                "by_step": by_step,
            }

    # --- 第四幕：ADR 完整零截断三栏对比卡 ---
    tradeoffs_pid = str(view_extras.get("tradeoffs_pid") or _TRADEOFFS_PANEL_ID)
    ordered_adr_rows = list(view_extras.get("ordered_adr_rows") or [])
    adr_fork_meta = view_extras.get("adr_fork_meta") or {}
    adrs_by_id = {
        str(a.get("id") or ""): a
        for a in (norm.get("adrs") or [])
        if isinstance(a, dict) and str(a.get("id") or "").strip()
    }
    tr_cards: dict[str, dict] = {}
    tr_by_adr: dict[str, str] = {}
    tr_by_node: dict[str, str] = {}
    tr_step_to_adr: list[str] = []
    tr_adr_step_idx: dict[str, int] = {}
    tr_adr_q_node: dict[str, str] = {}
    for idx, row in enumerate(ordered_adr_rows):
        adr_id = str(row.get("adr_id") or f"ADR-{idx + 1}")
        uid = str(row.get("unit_id") or f"unit:adr:{adr_id}")
        adr_obj = adrs_by_id.get(adr_id) or {}
        chosen_full = _clean_inspector_text(adr_obj.get("decision") or row.get("chosen"), "采纳既定方案设计")
        rej_items: list[str] = []
        for alt in adr_obj.get("rejected_alternatives") or []:
            if not isinstance(alt, dict):
                continue
            opt = _clean_inspector_text(alt.get("option") or alt.get("name"))
            rsn = _clean_inspector_text(alt.get("reason") or alt.get("why_rejected"))
            if opt and rsn:
                rej_items.append(f"{opt} —— 短板：{rsn}")
            elif opt or rsn:
                rej_items.append(opt or rsn)
        if not rej_items:
            rej_items.append(_clean_inspector_text(row.get("rejected"), "未声明显式淘汰备选"))
        impact_full = _clean_inspector_text(adr_obj.get("tradeoff") or row.get("impact"), "限定在既定模块与契约边界内。")
        topic_full = _clean_inspector_text(adr_obj.get("title") or row.get("topic"), adr_id)
        risk_lbl = "高风险决策" if (row.get("high_risk") or adr_obj.get("high_risk")) else "关键决策"
        ck = f"adr:{adr_id}"
        tr_cards[ck] = {
            "act": "act-4",
            "badge": f"{risk_lbl} · {adr_id}",
            "title": topic_full,
            "drill_anchor": f"appendix-adr-{plan_ir.safe_archify_id(adr_id)}",
            "drill_label": "下钻查看关联契约明细",
            "sections": [
                {"label": "采纳方案设计", "kind": "adopt", "items": [chosen_full]},
                {"label": "淘汰方案与致命短板", "kind": "reject", "items": rej_items},
                {"label": "外部影响与权衡边界", "kind": "impact", "items": [impact_full]},
            ],
        }
        tr_by_adr[uid] = ck
        tr_step_to_adr.append(uid)
        tr_adr_step_idx[uid] = idx
        fmeta = adr_fork_meta.get(uid) or {}
        for nk in ("q_id", "yes_id", "no_id", "imp_id"):
            nid = str(fmeta.get(nk) or "")
            if nid:
                tr_by_node[nid] = ck
        if fmeta.get("q_id"):
            tr_adr_q_node[uid] = str(fmeta["q_id"])

    if tr_cards:
        first_uid = str(view_extras.get("first_adr_uid") or tr_step_to_adr[0])
        inspector[tradeoffs_pid] = {
            "default_key": tr_by_adr.get(first_uid, next(iter(tr_cards.keys()))),
            "cards": tr_cards,
            "by_adr": tr_by_adr,
            "by_node": tr_by_node,
            "step_to_adr": tr_step_to_adr,
            "adr_step_idx": tr_adr_step_idx,
            "adr_q_node": tr_adr_q_node,
        }

    return inspector


def _extract_diagram_block_html(raw_html: str, diag_id: str) -> str:
    m = re.search(rf'<div\b[^>]*\bid="{re.escape(diag_id)}"[^>]*>', raw_html)
    if not m:
        return ""
    end = _find_matching_div_end(raw_html, m.start())
    if end < 0:
        return ""
    return raw_html[m.start():end]


def _inject_adr_fork_figures(
    html_text: str,
    tradeoffs_pid: str,
    first_adr_uid: str,
    first_adr_diag_id: str,
    extra_adr_blocks: list[tuple[str, str]],
) -> str:
    """将第 1 条与第 2..N 条 ADR 独立高清岔路口大图统一包装为 .osmp-adr-fig-slot 切换槽。"""
    if not first_adr_uid or not first_adr_diag_id:
        return html_text
    sec_m = re.search(rf'<section\b[^>]*\bid="{re.escape(tradeoffs_pid)}"[^>]*>', html_text)
    if not sec_m:
        return html_text
    sec_end = _find_matching_section_end(html_text, sec_m.start())
    if sec_end < 0:
        return html_text
    diag_m = re.search(
        rf'<div\b[^>]*\bid="{re.escape(first_adr_diag_id)}"[^>]*>',
        html_text[sec_m.start():sec_end],
    )
    if not diag_m:
        return html_text
    abs_start = sec_m.start() + diag_m.start()
    abs_end = _find_matching_div_end(html_text, abs_start)
    if abs_end < 0:
        return html_text
    first_block = html_text[abs_start:abs_end]
    slots = [f'<div class="osmp-adr-fig-slot" data-adr-fig="{_esc(first_adr_uid)}">{first_block}</div>']
    for uid, blk_html in extra_adr_blocks:
        if blk_html:
            slots.append(f'<div class="osmp-adr-fig-slot" data-adr-fig="{_esc(uid)}" hidden>{blk_html}</div>')
    return html_text[:abs_start] + "".join(slots) + html_text[abs_end:]


def _inject_panel_enhancements(
    raw_html: str,
    panel_to_unit: dict[str, str],
    panel_to_ce: dict[str, dict],
    units_by_id: dict[str, dict],
    act_tags: dict[str, str] | None = None,
    tradeoffs_body_html: str = "",
    act3_meta: list[dict] | None = None,
    inspector_panel_ids: set[str] | None = None,
) -> str:
    """在 Archify 渲染的 <section id="..."> 上注入四幕标记、全面板单舞台切换卡、渐进导航、穿透抽屉、第四幕选择器与 Stage-B 裁决框。"""
    edits: list[tuple[int, int, str]] = []
    act_map = act_tags or {}
    meta_list = [m for m in (act3_meta or []) if isinstance(m, dict) and m.get("panel_id")]
    folded_act3_pids = {str(m["panel_id"]) for m in meta_list[1:]} if len(meta_list) >= 2 else set()
    act3_all_pids = {str(m["panel_id"]) for m in meta_list}
    insp_pids = inspector_panel_ids or set()
    ol_steps_re = re.compile(r'<ol\b[^>]*\bclass="[^"]*\bsteps\b[^"]*"[^>]*>', re.IGNORECASE)

    ans_m = _ANSWER_SECTION_RE.search(raw_html)
    if ans_m and "data-osmp-act=" not in ans_m.group(1):
        edits.append((ans_m.start(1), ans_m.end(1), ans_m.group(1)[:-1] + ' data-osmp-act="act-1-background">'))

    for m in _PANEL_SECTION_RE.finditer(raw_html):
        open_tag = m.group(1)
        pid = m.group(2)
        uid = panel_to_unit.get(pid)
        ce = panel_to_ce.get(pid)
        act_name = act_map.get(pid)
        is_act2 = act_name == "act-2-architecture"
        is_tradeoffs = act_name == "act-4-tradeoffs" or pid == _TRADEOFFS_PANEL_ID
        is_act3 = pid in act3_all_pids or act_name == "act-3-algorithms"
        if not uid and not ce and not act_name and not is_tradeoffs and not is_act3:
            continue

        sec_end = _find_matching_section_end(raw_html, m.start())
        if sec_end < 0:
            continue

        new_open_tag = open_tag
        if pid in folded_act3_pids:
            new_open_tag = _append_html_class(new_open_tag, "osmp-alg-folded")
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

        # 每个第三幕机制面板头部都渲染同一组切换栏，原地切换如同丝滑单舞台 Tab。
        if pid in act3_all_pids and len(meta_list) >= 2:
            switcher_html = _build_alg_switcher_html(meta_list, active_pid=pid)
            if header_close >= 0:
                ins_pos = header_close + len("</header>")
                edits.append((ins_pos, ins_pos, switcher_html))
            else:
                edits.append((m.end(), m.end(), switcher_html))

        if is_act2 or is_act3 or is_tradeoffs:
            ol_m = ol_steps_re.search(raw_html, m.end(), sec_end)
            if ol_m:
                edits.append((ol_m.start(), ol_m.end(), _append_html_class(ol_m.group(0), "osmp-progressive-steps")))

        drawer_html = (
            f'<div class="osmp-inspector-drawer is-collapsed" data-inspector-for="{_esc(pid)}">'
            f'<button type="button" class="osmp-inspector-prompt" data-expand-inspector="{_esc(pid)}">'
            f'点击任一图节点或左侧条目，渐进展开该处的深度判据、边界对比与底层契约下钻 ▾'
            f'</button></div>'
            if pid in insp_pids
            else ""
        )
        if is_tradeoffs:
            combined_tail = drawer_html + (tradeoffs_body_html or "")
            if combined_tail:
                body_span = _find_panel_body_span(raw_html, m.end(), sec_end)
                ins_at = body_span[1] if body_span else sec_end
                edits.append((ins_at, ins_at, combined_tail))
        elif drawer_html:
            body_span = _find_panel_body_span(raw_html, m.end(), sec_end)
            ins_at = body_span[1] if body_span else sec_end
            edits.append((ins_at, ins_at, drawer_html))

        if ce:
            controls_html = _render_stage_b_controls_html(ce)
            edits.append((sec_end, sec_end, controls_html))

    edits.sort(key=lambda item: (item[0], item[1]), reverse=True)
    out = raw_html
    for start, end, repl in edits:
        out = out[:start] + repl + out[end:]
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
    panel_to_ce: dict[str, dict],
    stage_b: dict,
    active_fb: dict | None,
    proj: dict | None = None,
    orders: list | None = None,
    git_diff: dict | None = None,
    act_tags: dict[str, str] | None = None,
    act3_meta: list[dict] | None = None,
    tradeoffs_fork_map: dict[str, str] | None = None,
    inspector_data: dict | None = None,
    first_adr_uid: str = "",
    first_adr_diag_id: str = "",
    tradeoffs_pid: str = "",
    extra_adr_blocks: list[tuple[str, str]] | None = None,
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
    tradeoffs_rows = _build_tradeoffs_rows(norm, brief, units)
    tradeoffs_body_html = _render_tradeoffs_panel_body(
        tradeoffs_rows,
        expected_unit_ids,
        fork_map=tradeoffs_fork_map,
        first_adr_uid=first_adr_uid,
    )
    insp_obj = inspector_data if isinstance(inspector_data, dict) else {}

    enhanced = _inject_panel_enhancements(
        raw_explainer_html,
        panel_to_unit,
        panel_to_ce,
        units_by_id,
        act_tags=act_tags,
        tradeoffs_body_html=tradeoffs_body_html,
        act3_meta=act3_meta,
        inspector_panel_ids=set(insp_obj.keys()),
    )
    if first_adr_uid and first_adr_diag_id:
        enhanced = _inject_adr_fork_figures(
            enhanced,
            tradeoffs_pid or _TRADEOFFS_PANEL_ID,
            first_adr_uid,
            first_adr_diag_id,
            list(extra_adr_blocks or []),
        )

    appendix_html = _render_contract_appendix_html(
        norm=norm,
        proj=proj_obj,
        units=units,
        orders=orders_list,
        git_diff=diff_obj,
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

    status_label = "STAGE-B" if (stage_b.get("present") and stage_b.get("counterexamples")) else lock_info["status"]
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
    ssr_progress = f"已签字锁定 ({len(ordered_units)}/{len(ordered_units)})" if is_ssr_signed else f"0/{len(ordered_units)} 已确认"
    ssr_cta_cls = "osmp-primary-cta is-signed" if is_ssr_signed else "osmp-primary-cta"
    ssr_cta_label = "已签字锁定" if is_ssr_signed else f"待确认 {len(ordered_units)} 项"
    top_bar = (
        f'<div id="osmp-decision-bar" role="region" aria-label="OSMP Decision Dock">'
        f'<span id="osmp-status-pill" class="osmp-status-pill osmp-status-{_esc(status_label)}">{_esc(status_label)}</span>'
        f'<span id="osmp-progress">{_esc(ssr_progress)}</span>'
        f'<div class="osmp-jump-list">{jump_chips}</div>'
        f'<button type="button" id="osmp-open-delta" class="osmp-bar-btn">全量拓扑 Delta</button>'
        f'<button type="button" id="osmp-toggle-offline" class="osmp-bar-btn">离线命令</button>'
        f'<button type="button" id="osmp-primary-cta" class="{ssr_cta_cls}" disabled>{_esc(ssr_cta_label)}</button>'
        f'</div>'
        f'<div id="osmp-stale-banner" hidden></div>'
        f'<div id="osmp-cmd-receipt" hidden>命令回执：<code></code></div>'
    )
    offline_tools = (
        f'<details id="osmp-offline-tools" class="osmp-legend-bar">'
        f'<summary>图例、快捷键与离线 CLI 签字命令（J/K 切换 · Space 确认 · C 批注 · Cmd+Enter 提交 · Esc 关闭）</summary>'
        f'<div class="osmp-legend-inner">'
        f'<span>架构变更图例：</span>'
        f'<span class="op-add">+ ADD</span>'
        f'<span class="op-modify">~ MOD</span>'
        f'<span class="op-remove">- DEL</span>'
        f'<span class="op-keep">KEEP</span>'
        f'<button type="button" id="osmp-copy-cmd" class="osmp-bar-btn">复制签字命令</button>'
        f'<code id="osmp-sign-cmd-preview">{_esc(masked_sign_cmd)}</code>'
        f'</div>'
        f'</details>'
    )

    dock_data = {
        "change": plan.get("change", ""),
        "status": lock_info["status"],
        "plan_sha256": lock_info["current_sha256"],
        "ack_digest": lock_info["current_ack_digest"],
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
            "hard_blocks_count": len(stage_b.get("hard_blocks") or []),
            "counterexamples": [
                {"id": ce["id"], "kind": ce["kind"]}
                for ce in (stage_b.get("counterexamples") or [])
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
        f'<iframe id="osmp-delta-frame" title="Architecture Delta" srcdoc="{_esc(delta_html)}"></iframe>'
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
        f'<script type="application/json" id="osmp-inspector-data">{_safe_json_for_script(insp_obj)}</script>\n'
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
    cli_cmds = build_cli_commands(str(cdir), lock_info["current_sha256"], lock_info["current_ack_digest"])
    units = plan_ir.derive_review_units(plan)
    expected_unit_ids = {u["unit_id"] for u in units}

    explainer_doc, panel_to_unit, panel_to_ce, act_tags, act3_meta, tradeoffs_fork_map, view_extras = _build_explainer_doc(
        plan=plan,
        proj=proj,
        lock_info=lock_info,
        orders=orders,
        git_diff=git_diff,
        stage_b=stage_b,
        truth_envelope=truth_envelope,
        active_fb=active_fb,
    )
    norm_for_insp = plan_ir.normalize_plan(plan)
    brief_for_insp = proj.get("executive_brief") if isinstance(proj.get("executive_brief"), dict) else plan_ir.build_executive_brief_projection(norm_for_insp)
    inspector_data = _build_inspector_data(norm_for_insp, proj, brief_for_insp, units, view_extras)
    extra_adr_specs = list(view_extras.get("extra_adr_specs") or [])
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

        extra_adr_blocks: list[tuple[str, str]] = []
        if extra_adr_specs:
            adr_doc = {
                "schema_version": 1,
                "diagram_type": "explainer",
                "meta": {
                    "id": plan_ir.safe_archify_id(f"adr_forks_{norm_for_insp.get('change', 'plan')}"),
                    "title": "ADR 岔路口分叉图集",
                    "locale": "zh-CN",
                    "style": "clean",
                    "feedback_links": False,
                },
                "answer": {
                    "summary": "每条决策独立的双泳道三列岔路口高清分叉图集。",
                    "span": 12,
                },
                "panels": [
                    {
                        "id": str(item["panel_id"]),
                        "title": str(item["title"] or item["adr_id"]),
                        "span": 12,
                        "blocks": [
                            {
                                "id": str(item["diag_id"]),
                                "type": "diagram",
                                "diagramType": "workflow",
                                "spec": item["spec"],
                            }
                        ],
                    }
                    for item in extra_adr_specs
                ],
                "sources": [
                    {"id": "src_plan_adr", "title": f"plan.json ({norm_for_insp.get('change', '')})", "path": "plan.json"}
                ],
            }
            adr_json_path = stage / "adr_forks.explainer.json"
            adr_html_path = stage / "raw.adr_forks.html"
            adr_text = json.dumps(adr_doc, ensure_ascii=False, indent=2)
            adr_json_path.write_text(adr_text, encoding="utf-8")
            adr_ok, adr_err = _run_archify_cached(
                cli_cmd=cli_cmd,
                version_salt=version_salt,
                kind="adr-forks",
                canonical_key_text=adr_text,
                sub_args=[
                    "finalize",
                    "explainer",
                    str(adr_json_path),
                    str(adr_html_path),
                    "--no-update-notice",
                    "--writing",
                    "off",
                    "--json",
                ],
                out_file=adr_html_path,
            )
            if not adr_ok:
                rc = fail(lines, f"view:archify编译失败 adr_forks: {adr_err}", "view:archify编译失败")
                return rc, lines, ""
            raw_adr_html = adr_html_path.read_text(encoding="utf-8")
            for item in extra_adr_specs:
                blk = _extract_diagram_block_html(raw_adr_html, str(item["diag_id"]))
                if blk:
                    extra_adr_blocks.append((str(item["unit_id"]), blk))

        final_html, found_unit_ids = _inject_decision_dock(
            raw_explainer_html=raw_explainer_html,
            delta_html=raw_delta_html,
            plan=plan,
            lock_info=lock_info,
            cli_cmds=cli_cmds,
            truth_envelope=truth_envelope,
            units=units,
            panel_to_unit=panel_to_unit,
            panel_to_ce=panel_to_ce,
            stage_b=stage_b,
            active_fb=active_fb,
            proj=proj,
            orders=orders,
            git_diff=git_diff,
            act_tags=act_tags,
            act3_meta=act3_meta,
            tradeoffs_fork_map=tradeoffs_fork_map,
            inspector_data=inspector_data,
            first_adr_uid=str(view_extras.get("first_adr_uid") or ""),
            first_adr_diag_id=str(view_extras.get("first_adr_diag_id") or ""),
            tradeoffs_pid=str(view_extras.get("tradeoffs_pid") or ""),
            extra_adr_blocks=extra_adr_blocks,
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
