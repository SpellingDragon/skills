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
_UNIT_SECTION_RE = re.compile(r'<section\b[^>]*\bdata-unit-id="([^"]+)"')
_UNIT_CHECKBOX_RE = re.compile(r'<input\b[^>]*\btype="checkbox"[^>]*\bdata-unit-id="([^"]+)"')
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


def _build_answer_section(plan: dict, proj: dict, lock_info: dict, orders: list, stage_b: dict, truth_envelope: dict) -> dict:
    raw_symptom = _extract_raw_symptom(plan)
    headline, _ = _condense_headline(raw_symptom, limit=84)
    summary_text = _strip_banned_answer_words(f"变更目标：{headline}") if headline else f"变更目标：{plan.get('change', '')}"

    buckets = proj.get("summary_buckets") or {}
    comp_b = buckets.get("components") or {}
    edge_b = buckets.get("connections") or {}
    st_b = buckets.get("state_ownership") or {}
    imp_n = int(buckets.get("implicit_probe_edges") or 0)

    waves = sorted({int(wo.get("wave") or 1) for wo in orders})
    total_leaves = int(buckets.get("leaves") or 0)
    hb_n = len(stage_b.get("hard_blocks") or [])
    ce_n = len(stage_b.get("counterexamples") or [])

    reasons = [
        (
            f"爆炸半径分桶：组件 +{comp_b.get('added', 0)}/~{comp_b.get('modified', 0)}/-{comp_b.get('removed', 0)}/保留{comp_b.get('keep', 0)}，"
            f"契约边 +{edge_b.get('added', 0)}/~{edge_b.get('modified', 0)}/-{edge_b.get('removed', 0)}，"
            f"状态主权 +{st_b.get('added', 0)}/~{st_b.get('modified', 0)}/-{st_b.get('removed', 0)}，"
            f"未声明隐式耦合 {imp_n} 条。"
        ),
        f"并发排期：共 {len(waves)} 个波次、{len(orders)} 个互斥工单、{total_leaves} 片叶子。",
        (
            f"当前锁态：{lock_info.get('status', 'UNSIGNED')}；"
            f"6-Hash 计划摘要：{str(truth_envelope.get('plan_semantic_sha256') or '')[:12]}"
            + (f"；Stage-B 检出硬阻断 {hb_n} 项、软反例 {ce_n} 项。" if stage_b.get("present") else "。")
        ),
    ]

    f_gates = [g for g in (plan.get("f_gates") or []) if isinstance(g, dict)]
    if f_gates:
        fg = f_gates[0]
        q_txt = _sanitize_display_text(fg.get("question") or "").strip()
        a_txt = _sanitize_display_text(fg.get("answer") or "").strip()
        if q_txt or a_txt:
            reasons.append(f"核心必答：{q_txt} — {a_txt}" if (q_txt and a_txt) else (q_txt or a_txt))

    reasons = [_strip_banned_answer_words(r) for r in reasons[:4] if _strip_banned_answer_words(r)]
    scope_txt = _strip_banned_answer_words(
        f"变更：{plan.get('change', '')} · 锁态：{lock_info.get('status', 'UNSIGNED')} · "
        f"审阅控制台由 Archify 单向编译生成；批注与签字受 6-Hash 真源信封 CAS 校验约束。"
    )
    return {
        "summary": _escape_inline_md(summary_text),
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
) -> tuple[dict, dict[str, str], dict[str, dict]]:
    """构造规范化 Archify Explainer JSON，同时返回 panel_id -> unit_id 与 panel_id -> ce_dict 映射。"""
    id_reg = _IdRegistry(_ARCHIFY_RESERVED_IDS)
    panel_to_unit: dict[str, str] = {}
    panel_to_ce: dict[str, dict] = {}
    panels: list[dict] = []

    bijection = proj.get("unit_bijection_map") or {}
    norm = plan_ir.normalize_plan(plan)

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

    # 3. Stage-A 架构边界、暗耦合与状态主权（精确绑定 unit:architecture:diff）
    arch_uid = "unit:architecture:diff"
    arch_pid = _claim_unit_panel(arch_uid, "panel_unit_architecture_diff")
    arch_blocks: list[dict] = []

    one_hops = proj.get("one_hop_subgraphs") or []
    chosen_arch_spec = None
    for sub in one_hops:
        cand = sub.get("archify_spec") if isinstance(sub, dict) else None
        if isinstance(cand, dict) and cand.get("components"):
            chosen_arch_spec = cand
            break
    if chosen_arch_spec is None:
        chosen_arch_spec = proj.get("merged_architecture_spec") or {
            "schema_version": 1,
            "diagram_type": "architecture",
            "meta": {"title": f"{norm.get('change', 'plan')} Architecture", "output": "arch.html"},
            "components": [{"id": "workspace", "type": "backend", "label": "workspace"}],
        }
    arch_diag_id = id_reg.claim("diag_arch_delta")
    clean_arch_spec = _sanitize_arch_spec_details(chosen_arch_spec, f"{arch_diag_id}.html")

    comp_items = clean_arch_spec.get("components") or []
    if comp_items:
        step_items = []
        for idx, comp in enumerate(comp_items[:12]):
            cid = comp["id"]
            label = str(comp.get("label") or cid)
            chg = str(comp.get("change") or "unchanged")
            step_items.append({
                "id": id_reg.claim(f"arch_step_{idx + 1}_{cid}"),
                "text": _clean_text(f"{label}（{chg}）"),
                "detail": _clean_text(comp.get("detail") or comp.get("sublabel") or label),
                "target": {"diagram": arch_diag_id, "node": cid},
            })
        arch_blocks.append({
            "id": id_reg.claim("arch_steps"),
            "type": "steps",
            "items": step_items,
        })

    arch_blocks.append({
        "id": arch_diag_id,
        "type": "diagram",
        "diagramType": "architecture",
        "spec": clean_arch_spec,
    })

    implicit_edges = proj.get("implicit_edges") or []
    if implicit_edges:
        arch_blocks.append({
            "id": id_reg.claim("arch_implicit_callout"),
            "type": "callout",
            "level": "warning",
            "title": "未声明隐式共享状态信道",
            "text": f"Probe 检出 {len(implicit_edges)} 条未声明跨模块暗耦合边或共享状态信道。",
        })
        imp_items = []
        for imp in implicit_edges:
            writers = ", ".join(imp.get("writer_symbols") or []) or "-"
            readers = ", ".join(imp.get("reader_symbols") or []) or "-"
            imp_items.append(
                _escape_inline_md(
                    f"信道 {imp.get('channel', '')}（{imp.get('kind', '')}）："
                    f"{imp.get('from', '')} -> {imp.get('to', '')} | 写符号: {writers} | 读符号: {readers}"
                )
            )
        arch_blocks.append({
            "id": id_reg.claim("arch_implicit_list"),
            "type": "list",
            "ordered": False,
            "items": imp_items,
        })

    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    mod_entries = []
    for mod in arch.get("modules") or []:
        if not isinstance(mod, dict):
            continue
        mid = str(mod.get("id") or "")
        mop = str(mod.get("op") or "keep")
        _, badge = _OP_BADGE_META.get(mop, ("op-keep", mop.upper()))
        lines = [
            f"变更操作: {badge}",
            f"路径前缀: {_clean_text(mod.get('path_prefix'), '-')}",
            f"职责: {_clean_text(mod.get('role'), '-')}",
        ]
        for port in mod.get("ports") or []:
            if not isinstance(port, dict):
                continue
            p_op = str(port.get("op") or "keep")
            _, p_badge = _OP_BADGE_META.get(p_op, ("op-keep", p_op.upper()))
            brk = " [BREAKING]" if port.get("breaking") else ""
            syms = _clean_text(", ".join(str(s) for s in (port.get("symbols") or []) if s), "-")
            sig = _escape_inline_md(_sanitize_display_text(port.get("signature") or "-"))
            lines.append(f"端口 {_clean_text(port.get('name', ''), '')} ({p_badge}{brk}) | 符号: {syms} | 签名: {sig}")
        mod_entries.append({"key": _clamp_short(f"{mid} [{badge}]", mid or "module"), "value": "\n".join(lines)})

    for edge in arch.get("edges") or []:
        if not isinstance(edge, dict):
            continue
        eop = str(edge.get("op") or "keep")
        _, badge = _OP_BADGE_META.get(eop, ("op-keep", eop.upper()))
        mod_entries.append({
            "key": _clamp_short(f"契约边 {edge.get('from', '')} -> {edge.get('to', '')} [{badge}]", "edge"),
            "value": (
                f"契约: {_clean_text(edge.get('contract'), '-')} | "
                f"说明: {_clean_text(edge.get('reason'), '-')} | "
                f"关联叶: {_clean_text(', '.join(str(x) for x in (edge.get('leaves') or [])), '-')}"
            ),
        })

    if mod_entries:
        arch_blocks.append({"id": id_reg.claim("arch_modules_facts"), "type": "facts", "entries": mod_entries})

    st_entries = []
    for st in arch.get("state_ownership") or []:
        if not isinstance(st, dict):
            continue
        sop = str(st.get("op") or "keep")
        _, badge = _OP_BADGE_META.get(sop, ("op-keep", sop.upper()))
        kind = str(st.get("kind") or "authority")
        owner_mod = _clean_text(st.get("owner_module"), "-")
        carrier = _clean_text(st.get("carrier"), "-")
        if kind == "projection":
            desc = (
                f"类型: projection（派生投影） | 所属模块: {owner_mod} | 载体: {carrier} | "
                f"派生自: {_clean_text(st.get('derived_from'), '-')} | "
                f"失效条件: {_clean_text(st.get('invalidated_by'), '-')} | "
                f"重建方式: {_clean_text(st.get('rebuilt_by'), '-')}"
            )
        else:
            desc = f"类型: authority（权威真源） | 所属模块: {owner_mod} | 载体: {carrier}"
        st_entries.append({"key": _clamp_short(f"状态 {st.get('id', '')} [{badge}]", "state"), "value": desc})
    if st_entries:
        arch_blocks.append({"id": id_reg.claim("arch_state_facts"), "type": "facts", "entries": st_entries})

    panels.append({
        "id": arch_pid,
        "title": "架构边界、暗耦合与状态主权",
        "span": 12,
        "blocks": arch_blocks,
    })

    # 4. Stage-A ADR 取舍面板
    for idx, adr in enumerate(norm.get("adrs") or []):
        if not isinstance(adr, dict):
            continue
        raw_id = str(adr.get("id") or f"adr-{idx}")
        uid = f"unit:adr:{raw_id}"
        pid = _claim_unit_panel(uid, f"panel_{uid}")
        adr_blocks: list[dict] = []
        if adr.get("high_risk"):
            adr_blocks.append({
                "id": id_reg.claim(f"adr_risk_{raw_id}"),
                "type": "callout",
                "level": "warning",
                "title": "高风险架构决策",
                "text": _clean_text(adr.get("tradeoff") or adr.get("decision") or raw_id),
            })
        rows = [
            {
                "id": id_reg.claim(f"adr_adopt_{raw_id}"),
                "label": "采纳方案",
                "cells": [
                    {
                        "text": _clean_text(adr.get("decision"), "-"),
                        "assessment": "good",
                        "verdict": "采纳",
                    },
                    {
                        "text": _clean_text(adr.get("tradeoff"), "-"),
                    },
                ],
            }
        ]
        for r_idx, alt in enumerate(adr.get("rejected_alternatives") or []):
            if not isinstance(alt, dict):
                continue
            rows.append({
                "id": id_reg.claim(f"adr_rej_{raw_id}_{r_idx}"),
                "label": _clamp_short(f"淘汰：{alt.get('option') or alt.get('name') or f'备选{r_idx + 1}'}", "淘汰项"),
                "cells": [
                    {
                        "text": _clean_text(alt.get("option") or alt.get("name"), "-"),
                        "assessment": "bad",
                        "verdict": "已淘汰",
                    },
                    {
                        "text": _clean_text(alt.get("reason") or alt.get("why_rejected"), "-"),
                    },
                ],
            })
        adr_blocks.append({
            "id": id_reg.claim(f"adr_cmp_{raw_id}"),
            "type": "comparison",
            "labelColumn": "选项",
            "columns": ["方案", "依据 / 权衡"],
            "rows": rows,
        })
        if adr.get("context"):
            adr_blocks.append({
                "id": id_reg.claim(f"adr_ctx_{raw_id}"),
                "type": "prose",
                "text": _clean_text(f"决策背景：{adr['context']}"),
            })
        panels.append({
            "id": pid,
            "title": _clamp_short(f"ADR {raw_id}：{adr.get('title', '')}", raw_id),
            "span": 12,
            "blocks": adr_blocks,
        })

    # 5. Stage-A 核心逻辑分叉时序与状态机
    core_logic = norm.get("core_logic") if isinstance(norm.get("core_logic"), dict) else {}
    for idx, seq in enumerate(core_logic.get("sequences") or []):
        if not isinstance(seq, dict):
            continue
        raw_id = str(seq.get("id") or f"seq-{idx}")
        uid = f"unit:sequence:{raw_id}"
        pid = _claim_unit_panel(uid, f"panel_{uid}")
        seq_diag_id = id_reg.claim(f"diag_seq_{raw_id}")
        seq_spec, step_refs = _build_sequence_archify_spec(seq, seq_diag_id)
        seq_blocks: list[dict] = []
        if seq_spec and step_refs:
            seq_blocks.append({
                "id": id_reg.claim(f"seq_steps_{raw_id}"),
                "type": "steps",
                "items": [
                    {
                        "id": id_reg.claim(f"seq_step_{raw_id}_{s_idx}"),
                        "text": _clean_text(ref["label"]),
                        "detail": _clean_text(ref["detail"]),
                        "target": {"diagram": seq_diag_id, "node": ref["node"], "edges": [ref["edge"]]},
                    }
                    for s_idx, ref in enumerate(step_refs[:12])
                ],
            })
            seq_blocks.append({
                "id": seq_diag_id,
                "type": "diagram",
                "diagramType": "sequence",
                "spec": seq_spec,
            })

        fork = seq.get("fork") if isinstance(seq.get("fork"), dict) else {}
        before_actions = "\n".join(
            _escape_inline_md(_sanitize_display_text(item.get("action") or ""))
            for item in (fork.get("branch_before") or [])
            if isinstance(item, dict) and item.get("action")
        ) or "-"
        after_actions = "\n".join(
            _escape_inline_md(_sanitize_display_text(item.get("action") or ""))
            for item in (fork.get("branch_after") or [])
            if isinstance(item, dict) and item.get("action")
        ) or "-"
        seq_blocks.append({
            "id": id_reg.claim(f"seq_fork_cmp_{raw_id}"),
            "type": "comparison",
            "labelColumn": "分叉维度",
            "columns": ["Before（旧路径）", "After（新路径）"],
            "rows": [
                {
                    "id": id_reg.claim(f"seq_row_div_{raw_id}"),
                    "label": "分叉点",
                    "cells": [
                        {"text": _clean_text(fork.get("divergence_point"), "-")},
                        {"text": _clean_text(fork.get("equivalence"), "behavioral_change")},
                    ],
                },
                {
                    "id": id_reg.claim(f"seq_row_guard_{raw_id}"),
                    "label": "守卫条件",
                    "cells": [
                        {"text": _clean_text(fork.get("guard_before"), "-"), "assessment": "caution", "verdict": "Before"},
                        {"text": _clean_text(fork.get("guard_after"), "-"), "assessment": "good", "verdict": "After"},
                    ],
                },
                {
                    "id": id_reg.claim(f"seq_row_act_{raw_id}"),
                    "label": "分支动作",
                    "cells": [
                        {"text": before_actions, "assessment": "caution", "verdict": "旧行为"},
                        {"text": after_actions, "assessment": "good", "verdict": "新行为"},
                    ],
                },
            ],
        })
        panels.append({
            "id": pid,
            "title": _clamp_short(f"时序分叉 {raw_id}：{seq.get('title', '')}", raw_id),
            "span": 12,
            "blocks": seq_blocks,
        })

    for idx, sm in enumerate(core_logic.get("state_machines") or []):
        if not isinstance(sm, dict):
            continue
        raw_id = str(sm.get("id") or f"sm-{idx}")
        uid = f"unit:state_machine:{raw_id}"
        pid = _claim_unit_panel(uid, f"panel_{uid}")
        sm_diag_id = id_reg.claim(f"diag_sm_{raw_id}")
        sm_spec = _build_lifecycle_archify_spec(sm, sm_diag_id)
        sm_blocks: list[dict] = []
        if sm_spec:
            sm_blocks.append({
                "id": sm_diag_id,
                "type": "diagram",
                "diagramType": "lifecycle",
                "spec": sm_spec,
            })
        invariants = [str(inv).strip() for inv in (sm.get("invariants") or []) if str(inv).strip()]
        if invariants:
            sm_blocks.append({
                "id": id_reg.claim(f"sm_inv_{raw_id}"),
                "type": "list",
                "ordered": False,
                "items": [_clean_text(f"不变量：{inv}") for inv in invariants],
            })
        tr_entries = []
        for t_idx, tr in enumerate(sm.get("transitions") or []):
            if not isinstance(tr, dict):
                continue
            tid = str(tr.get("id") or f"T-{t_idx + 1}")
            top = str(tr.get("op") or "keep")
            _, badge = _OP_BADGE_META.get(top, ("op-keep", top.upper()))
            fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
            val_lines = [
                f"转移: {tr.get('from_state', '')} -> {tr.get('to_state', '')} [{badge}]",
                f"事件: {_clean_text(tr.get('event'), '-')}",
                f"守卫: {_clean_text(tr.get('guard'), '-')}",
                f"动作: {_clean_text(tr.get('action'), '-')}",
                f"DISK: {_clean_text(fp.get('disk'), '-')}",
                f"MEM: {_clean_text(fp.get('memory'), '-')}",
                f"RETRY: {_clean_text(fp.get('retry'), '-')}",
            ]
            tr_entries.append({"key": _clamp_short(f"{tid} [{badge}]", tid), "value": "\n".join(val_lines)})
        if tr_entries:
            sm_blocks.append({"id": id_reg.claim(f"sm_tr_facts_{raw_id}"), "type": "facts", "entries": tr_entries})
        else:
            sm_blocks.append({"id": id_reg.claim(f"sm_empty_{raw_id}"), "type": "prose", "text": "未声明状态转移。"})
        panels.append({
            "id": pid,
            "title": _clamp_short(f"状态机 {raw_id}：{sm.get('title', '')}", raw_id),
            "span": 12,
            "blocks": sm_blocks,
        })

    # 6. 并发波次工单泳道（完整无截断列表）
    wo_pid = id_reg.claim("work_orders_dag", preferred="work-orders-dag")
    wo_diag_id = id_reg.claim("diag_work_orders")
    wo_spec = _build_workflow_archify_spec(orders, wo_diag_id)
    wo_blocks: list[dict] = []
    if wo_spec:
        wo_blocks.append({
            "id": wo_diag_id,
            "type": "diagram",
            "diagramType": "workflow",
            "spec": wo_spec,
        })
    if orders:
        wo_items = []
        for wo in orders:
            leaves_txt = ", ".join(str(x) for x in (wo.get("leaves") or [])) or "-"
            touches_txt = ", ".join(str(x) for x in (wo.get("touches") or [])) or "-"
            shared_txt = ", ".join(str(x) for x in (wo.get("shared_touches") or []))
            shared_seg = f" | 共享写面: {shared_txt}" if shared_txt else ""
            wo_items.append(
                _escape_inline_md(
                    f"{wo.get('wo_id', '')}（Wave {wo.get('wave', 1)} · {wo.get('status', 'pending')} · "
                    f"weight: {wo.get('weight', 1)} · reason: {wo.get('batch_reason', 'atomic')}）"
                    f" | 叶: {leaves_txt} | 写面: {touches_txt}{shared_seg}"
                )
            )
        wo_blocks.append({"id": id_reg.claim("wo_list"), "type": "list", "ordered": False, "items": wo_items})
    else:
        wo_blocks.append({"id": id_reg.claim("wo_empty"), "type": "prose", "text": "当前计划无可执行工单。"})
    panels.append({
        "id": wo_pid,
        "title": f"并发波次工单泳道（{len(orders)} 单）",
        "span": 12,
        "blocks": wo_blocks,
    })

    # 7. 未决 Stage-A 批注历史回显（若存在同哈希 feedback.json）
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

    # 8. 全量真实 git diff 备查面板
    diff_pid = id_reg.claim("git_diff_reference", preferred="git-diff-reference")
    diff_blocks: list[dict] = []
    if git_diff.get("available") and git_diff.get("files"):
        for f_idx, finfo in enumerate(git_diff["files"]):
            lines_out = []
            for hunk in finfo.get("hunks") or []:
                lines_out.append(hunk.get("header") or "")
                for ln in hunk.get("lines") or []:
                    prefix = {"add": "+", "del": "-", "ctx": " "}.get(ln.get("type"), "")
                    lines_out.append(f"{prefix}{ln.get('text', '')}")
            full_text = "\n".join(lines_out) or "(empty diff)"
            title_base = f"{finfo.get('status', 'modified')} {finfo.get('path', '')} (+{finfo.get('additions', 0)}/-{finfo.get('deletions', 0)})"
            for c_idx, chunk in enumerate(_chunk_text(full_text)):
                part_suffix = f" [part {c_idx + 1}]" if c_idx > 0 else ""
                diff_blocks.append({
                    "id": id_reg.claim(f"diff_snip_{f_idx}_{c_idx}"),
                    "type": "snippet",
                    "language": "diff",
                    "title": _clamp_short(title_base + part_suffix, "diff"),
                    "text": _sanitize_display_text(chunk),
                })
    else:
        diff_blocks.append({
            "id": id_reg.claim("diff_empty"),
            "type": "prose",
            "text": "当前工作树相对基线无代码差异，或不在 Git 仓库中。",
        })
    panels.append({
        "id": diff_pid,
        "title": _clamp_short(
            f"真实 Git Diff 备查（+{git_diff.get('total_additions', 0)}/-{git_diff.get('total_deletions', 0)}）",
            "真实 Git Diff 备查",
        ),
        "span": 12,
        "blocks": diff_blocks,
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
    return doc, panel_to_unit, panel_to_ce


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
    document.querySelectorAll(".osmp-unit-notes").forEach(function (box) {
      var uid = box.getAttribute("data-notes-for");
      var list = state.notes.filter(function (n) { return n.unit_id === uid; });
      box.textContent = list.length ? ("批注草稿(" + list.length + "): " + list.map(function (x) { return x.body; }).join(" | ")) : "";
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

  function focusPanelByIndex(idx) {
    var allUnits = unitIds();
    if (!allUnits.length) return;
    state.focusIdx = ((idx % allUnits.length) + allUnits.length) % allUnits.length;
    var uid = allUnits[state.focusIdx];
    document.querySelectorAll("section.panel.osmp-focused").forEach(function (el) { el.classList.remove("osmp-focused"); });
    var target = document.querySelector('section.panel[data-unit-id="' + uid + '"]');
    if (target) {
      target.classList.add("osmp-focused");
      target.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function openNoteDialog(uid, preQuote) {
    var dlg = document.getElementById("osmp-note-dialog");
    if (!dlg) return;
    dlg.setAttribute("data-unit-id", uid || (unitIds()[state.focusIdx] || ""));
    var sel = "";
    try { sel = String(window.getSelection ? window.getSelection() : "").trim(); } catch (_e) {}
    dlg.querySelector("#osmp-note-unit-label").textContent = "单元：" + dlg.getAttribute("data-unit-id");
    dlg.querySelector("#osmp-note-quote").value = preQuote || sel || "";
    dlg.querySelector("#osmp-note-body").value = "";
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
    var nodeEl = t.closest && t.closest("[data-node-id]");
    if (nodeEl) {
      var sec = nodeEl.closest("section.panel[data-unit-id]");
      if (sec) {
        openNoteDialog(sec.getAttribute("data-unit-id"), "node:" + nodeEl.getAttribute("data-node-id"));
      }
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
      var secEl = document.querySelector('section.panel[data-unit-id="' + unit + '"]');
      state.notes.push({
        id: "FB-" + (state.notes.length + 1),
        unit_id: unit,
        panel_id: secEl ? secEl.id : "",
        quote: quote,
        body: body
      });
      saveState();
      if (dlg.close) dlg.close();
      updateUI();
      return;
    }
    if (t.id === "osmp-note-cancel") {
      var dlg2 = document.getElementById("osmp-note-dialog");
      if (dlg2 && dlg2.close) dlg2.close();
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


def _render_unit_details_html(unit: dict) -> str:
    cps = unit.get("checkpoints") or []
    items_html = []
    for cp in cps:
        if not isinstance(cp, dict):
            continue
        leaves = ", ".join(str(x) for x in (cp.get("leaves") or [])) or "-"
        items_html.append(
            f"<li><strong>{_esc_disp(cp.get('title', cp.get('id', '')))}</strong>："
            f"{_esc_disp(cp.get('detail', ''))} <span>（叶：{_esc(leaves)}）</span></li>"
        )
    if not items_html:
        return ""
    return (
        f'<details class="osmp-unit-details">'
        f'<summary>原始检查点明细（{len(items_html)} 项，支持 Cmd+F 搜索）</summary>'
        f'<ul>{"".join(items_html)}</ul>'
        f'</details>'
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


def _inject_panel_enhancements(
    raw_html: str,
    panel_to_unit: dict[str, str],
    panel_to_ce: dict[str, dict],
    units_by_id: dict[str, dict],
) -> str:
    """在 Archify 渲染的 <section id="..."> 上注入 data-unit-id、原位批准开关、检查点折叠与 Stage-B 裁决框。"""
    edits: list[tuple[int, int, str]] = []

    for m in _PANEL_SECTION_RE.finditer(raw_html):
        open_tag = m.group(1)
        pid = m.group(2)
        uid = panel_to_unit.get(pid)
        ce = panel_to_ce.get(pid)
        if not uid and not ce:
            continue

        sec_end = _find_matching_section_end(raw_html, m.start())
        if sec_end < 0:
            continue

        if uid:
            new_open = open_tag[:-1] + f' data-unit-id="{_esc(uid)}">'
            edits.append((m.start(), m.end(), new_open))

            dock_ctrl = (
                f'<div class="osmp-unit-dock">'
                f'<label class="osmp-unit-toggle">'
                f'<input type="checkbox" data-unit-id="{_esc(uid)}">'
                f'<span>已确认</span></label>'
                f'<button type="button" class="osmp-note-btn" data-note-unit="{_esc(uid)}">[C 批注]</button>'
                f'</div>'
            )
            header_close = raw_html.find("</header>", m.end(), sec_end)
            if header_close >= 0:
                edits.append((header_close, header_close, dock_ctrl))
            else:
                edits.append((m.end(), m.end(), dock_ctrl))

            unit_obj = units_by_id.get(uid) or {}
            details_html = _render_unit_details_html(unit_obj)
            notes_slot = f'<div class="osmp-unit-notes" data-notes-for="{_esc(uid)}"></div>'
            edits.append((sec_end, sec_end, notes_slot + details_html))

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
) -> tuple[str, set[str]]:
    units_by_id = {u["unit_id"]: u for u in units}
    enhanced = _inject_panel_enhancements(raw_explainer_html, panel_to_unit, panel_to_ce, units_by_id)
    found_unit_ids = set(_UNIT_SECTION_RE.findall(enhanced)) & set(_UNIT_CHECKBOX_RE.findall(enhanced))

    status_label = "STAGE-B" if (stage_b.get("present") and stage_b.get("counterexamples")) else lock_info["status"]
    ce_sha = str(truth_envelope.get("counterexamples_sha256") or "NONE")
    storage_ns = f"osmp:v3:{plan.get('change', '')}:{lock_info['current_sha256']}:{ce_sha}"

    counts_by_kind: dict[str, int] = {}
    for u in units:
        k = str(u.get("kind") or "")
        counts_by_kind[k] = counts_by_kind.get(k, 0) + 1

    jump_chips = "".join(
        f'<button type="button" class="osmp-jump-chip" data-jump-unit="{_esc(u["unit_id"])}" '
        f'title="{_esc_disp(u.get("title", u["unit_id"]))}">{_esc(_short_jump_label(u, counts_by_kind))}</button>'
        for u in units
    )

    masked_sign_cmd = cli_cmds["sign_cmd"].split("--ack ")[0] + "--ack '<勾选全部审阅焦点后解锁>'"
    sign_cmd_prefix = cli_cmds["sign_cmd"].split("--ack ")[0] + "--ack "
    is_ssr_signed = status_label == "SIGNED"
    ssr_progress = f"已签字锁定 ({len(units)}/{len(units)})" if is_ssr_signed else f"0/{len(units)} 已确认"
    ssr_cta_cls = "osmp-primary-cta is-signed" if is_ssr_signed else "osmp-primary-cta"
    ssr_cta_label = "已签字锁定" if is_ssr_signed else f"待确认 {len(units)} 项"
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

    raw_symptom = _extract_raw_symptom(plan)
    _, was_condensed = _condense_headline(raw_symptom, limit=84)
    if was_condensed and raw_symptom:
        full_why_html = (
            f'<details id="osmp-full-why" class="osmp-full-why">'
            f'<summary>展开完整变更意图全文（{len(raw_symptom)} 字）</summary>'
            f'<p>{_esc_disp(raw_symptom)}</p>'
            f'</details>'
        )
        ans_m = re.search(r'(<section\b[^>]*\bid="answer"[^>]*>.*?)(</section>)', enhanced, re.S)
        if ans_m:
            enhanced = enhanced[: ans_m.start(2)] + full_why_html + enhanced[ans_m.start(2) :]
        else:
            offline_tools = full_why_html + "\n" + offline_tools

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
            for u in units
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
        enhanced = enhanced.replace("</main>", f"</main>\n{offline_tools}", 1)
    else:
        data_scripts = f"{offline_tools}\n{data_scripts}"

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

    explainer_doc, panel_to_unit, panel_to_ce = _build_explainer_doc(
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
            panel_to_ce=panel_to_ce,
            stage_b=stage_b,
            active_fb=active_fb,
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
