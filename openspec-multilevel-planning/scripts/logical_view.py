#!/usr/bin/env python3
"""离线自包含交互式逻辑执行计划渲染器（⚙ logical_view）。

架构约束：仅依赖标准库、plan_ir、leaf（只读台账）与 verdict；零外部 CDN 脚本/样式；严禁反向导入 osmp 或 plan_compile。
"""
import html
import json
import os
import re
import shlex
import sys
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


def _sanitize_display_text(text) -> str:
    raw = str(text if text is not None else "")
    for old, new in _DISPLAY_TEXT_SUBS:
        if old in raw:
            raw = raw.replace(old, new)
    return raw


def _sanitize_json_payload(obj):
    if isinstance(obj, str):
        return _sanitize_display_text(obj)
    if isinstance(obj, list):
        return [_sanitize_json_payload(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _sanitize_json_payload(v) for k, v in obj.items()}
    return obj


def _esc(text) -> str:
    return html.escape(str(text if text is not None else ""), quote=True)


def _esc_disp(text) -> str:
    return _esc(_sanitize_display_text(text))


def _sanitize_wo_token(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", text)


def _char_units(ch: str) -> int:
    return 2 if ord(ch) > 0x2E7F else 1


def _wrap_text(text, max_units: int = 38, max_lines: int = 3) -> list:
    clean = " ".join(_sanitize_display_text(text).split())
    if not clean:
        return ["-"]
    lines = []
    cur = []
    cur_u = 0
    for ch in clean:
        u = _char_units(ch)
        if cur and cur_u + u > max_units:
            lines.append("".join(cur).strip())
            if len(lines) >= max_lines:
                last = lines[-1]
                if len(last) > 2:
                    lines[-1] = last[:-2].rstrip() + ".."
                return lines
            cur = [] if ch == " " else [ch]
            cur_u = 0 if ch == " " else u
        else:
            cur.append(ch)
            cur_u += u
    if cur:
        lines.append("".join(cur).strip())
    return lines[:max_lines] or ["-"]


def _svg_text_lines(x: int, y: int, lines: list, line_h: int = 16, **attrs) -> str:
    attr_parts = []
    for key, val in attrs.items():
        attr_name = key.rstrip("_").replace("_", "-")
        attr_parts.append(f'{attr_name}="{_esc(val)}"')
    attr_str = (" " + " ".join(attr_parts)) if attr_parts else ""
    out = []
    for idx, line in enumerate(lines):
        out.append(f'<text x="{x}" y="{y + idx * line_h}"{attr_str}>{_esc(line)}</text>')
    return "".join(out)


def proven_leaves_of(change_dir) -> set:
    rows = leaf.read_ledger(str(change_dir))
    latest = {}
    for cells in rows:
        if len(cells) >= 6:
            latest[(cells[1].strip(), cells[2].strip())] = cells[5].strip()
    return {f"{dom}#{lid}" for (dom, lid), code in latest.items() if code == "0"}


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
                "milestone": dom.get("milestone") or dom["responsibility"],
                "leaf_id": lf["id"],
                "goal": lf["goal"],
                "symptom_ids": list(lf["symptom_ids"]),
                "touches": list(lf["touches"]),
                "verify": lf["verify"],
                "anchors": dict(lf["anchors"]),
                "prereqs": sorted(graph.get(fid, set())),
                "wave": wave_of(fid),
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

        orders.append({
            "wo_id": wo_id,
            "wave": max(m["wave"] for m in members),
            "leaves": fids,
            "leaf_details": members,
            "touches": ordered_touches,
            "shared_touches": shared,
            "merged": len(members) > 1,
            "status": status,
        })
    return orders


def compute_work_orders(plan: dict, proven_set=None) -> list:
    """按拓扑波次 + 波内 touches 连通分量计算完整逻辑里程碑工单 DAG。"""
    proven = set(proven_set or ())
    records, _, _ = _all_leaf_records(plan)
    by_wave = {}
    for rec in records:
        by_wave.setdefault(rec["wave"], []).append(rec)

    all_orders = []
    leaf_to_wo = {}
    for w in sorted(by_wave):
        w_orders = group_touch_components(by_wave[w], proven_set=proven)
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
    """在当前未完成且前置全部已证的就绪叶集合上，按 touches 连通分量求当轮可并发工单集。"""
    proven = set(proven_set or ())
    records, _, graph = _all_leaf_records(plan)
    ready = [
        rec for rec in records
        if rec["full_id"] not in proven and graph.get(rec["full_id"], set()).issubset(proven)
    ]
    return group_touch_components(ready, proven_set=proven)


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
    }


_OP_META = {
    "add": ("op-add", "+ ADD", "#16a34a", "#f0fdf4", "none"),
    "modify": ("op-modify", "~ MOD", "#d97706", "#fffbeb", "none"),
    "remove": ("op-remove", "- DEL", "#dc2626", "#fef2f2", "6,4"),
    "keep": ("op-keep", "KEEP", "#475569", "#ffffff", "none"),
}


def _op_badge_html(op: str) -> str:
    cls, label, _, _, _ = _OP_META.get(op, ("op-keep", str(op), "#475569", "#ffffff", "none"))
    return f'<span class="op-badge {cls}">{_esc(label)}</span>'


def _render_adr_svg(adr: dict, unit: dict = None) -> str:
    """渲染 ADR 采纳方案 vs 否决备选对比流图（data-svg-kind="adr"）。"""
    adr = adr if isinstance(adr, dict) else {}
    aid = str(adr.get("id") or "ADR")
    tok = _sanitize_wo_token(aid)
    high_risk = bool(adr.get("high_risk"))
    alts = [a for a in (adr.get("rejected_alternatives") or []) if isinstance(a, dict)]

    title_lines = _wrap_text(adr.get("title", ""), max_units=24, max_lines=3)
    leaves_txt = ", ".join(adr.get("leaves") or []) or "-"
    leaves_lines = _wrap_text(f"承载叶: {leaves_txt}", max_units=24, max_lines=2)
    ctx_h = max(116, 62 + len(title_lines) * 16 + len(leaves_lines) * 14)

    dec_lines = _wrap_text(adr.get("decision", ""), max_units=44, max_lines=4)
    adopt_h = max(88, 44 + len(dec_lines) * 16)

    rej_cards = []
    for alt in alts:
        opt_lines = _wrap_text(alt.get("option", ""), max_units=42, max_lines=2)
        rsn_lines = _wrap_text(f"否决原因: {alt.get('reason', '')}", max_units=44, max_lines=3)
        rh = max(78, 38 + len(opt_lines) * 16 + len(rsn_lines) * 15)
        rej_cards.append((alt, opt_lines, rsn_lines, rh))

    trade_lines = _wrap_text(adr.get("tradeoff", ""), max_units=26, max_lines=5)
    trade_h = max(106, 52 + len(trade_lines) * 16)

    mid_gap = 16
    mid_total_h = adopt_h + sum(c[3] + mid_gap for c in rej_cards)
    svg_w = 1040
    svg_h = max(ctx_h, mid_total_h, trade_h) + 48

    ctx_x, ctx_w = 24, 232
    mid_x, mid_w = 310, 412
    trd_x, trd_w = 776, 240
    ctx_y = max(24, (svg_h - ctx_h) // 2)
    trd_y = max(24, (svg_h - trade_h) // 2)

    elems = []
    ctx_badge_bg = "#fee2e2" if high_risk else "#e0e7ff"
    ctx_badge_fg = "#b91c1c" if high_risk else "#3730a3"
    ctx_badge_lbl = "HIGH RISK" if high_risk else "ADR"
    elems.append(
        f'<g class="adr-context">'
        f'<title>{_esc_disp(aid)}: {_esc_disp(adr.get("title", ""))}</title>'
        f'<rect x="{ctx_x}" y="{ctx_y}" width="{ctx_w}" height="{ctx_h}" rx="10" fill="#f8fafc" stroke="#0f172a" stroke-width="2"/>'
        f'<rect x="{ctx_x + 12}" y="{ctx_y + 10}" width="78" height="20" rx="4" fill="{ctx_badge_bg}"/>'
        f'<text x="{ctx_x + 51}" y="{ctx_y + 24}" text-anchor="middle" font-size="10" font-weight="800" fill="{ctx_badge_fg}">{ctx_badge_lbl}</text>'
        f'<text x="{ctx_x + 100}" y="{ctx_y + 24}" font-size="12" font-weight="800" fill="#0f172a">{_esc_disp(aid)}</text>'
        + _svg_text_lines(ctx_x + 12, ctx_y + 48, title_lines, 16, font_size="12", font_weight="700", fill="#1e293b")
        + _svg_text_lines(ctx_x + 12, ctx_y + 52 + len(title_lines) * 16, leaves_lines, 14, font_size="10", fill="#64748b")
        + "</g>"
    )

    cur_y = max(24, (svg_h - mid_total_h) // 2)
    adopt_y = cur_y
    adopt_cy = adopt_y + adopt_h // 2
    ctx_rx = ctx_x + ctx_w
    ctx_cy = ctx_y + ctx_h // 2

    c_x1 = (ctx_rx + mid_x) // 2
    elems.append(
        f'<path d="M {ctx_rx} {ctx_cy} C {c_x1} {ctx_cy}, {c_x1} {adopt_cy}, {mid_x - 3} {adopt_cy}" '
        f'fill="none" stroke="#16a34a" stroke-width="2.6" marker-end="url(#adr-ok-{tok})"/>'
    )
    elems.append(
        f'<g class="adr-adopted">'
        f'<title>采纳方案: {_esc_disp(adr.get("decision", ""))}</title>'
        f'<rect x="{mid_x}" y="{adopt_y}" width="{mid_w}" height="{adopt_h}" rx="10" fill="#f0fdf4" stroke="#16a34a" stroke-width="2.4"/>'
        f'<circle cx="{mid_x + 22}" cy="{adopt_y + 20}" r="9" fill="#16a34a"/>'
        f'<path d="M {mid_x + 17} {adopt_y + 20} L {mid_x + 21} {adopt_y + 24} L {mid_x + 28} {adopt_y + 15}" fill="none" stroke="#ffffff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<text x="{mid_x + 38}" y="{adopt_y + 24}" font-size="11" font-weight="800" fill="#15803d">ADOPTED · 采纳决策</text>'
        + _svg_text_lines(mid_x + 14, adopt_y + 44, dec_lines, 16, font_size="11.5", fill="#0f172a")
        + "</g>"
    )

    t_x1 = (mid_x + mid_w + trd_x) // 2
    trd_cy = trd_y + trade_h // 2
    elems.append(
        f'<path d="M {mid_x + mid_w} {adopt_cy} C {t_x1} {adopt_cy}, {t_x1} {trd_cy}, {trd_x - 3} {trd_cy}" '
        f'fill="none" stroke="#d97706" stroke-width="2.2" marker-end="url(#adr-trd-{tok})"/>'
    )

    cur_y += adopt_h + mid_gap
    for alt, opt_lines, rsn_lines, rh in rej_cards:
        rcy = cur_y + rh // 2
        elems.append(
            f'<path d="M {ctx_rx} {ctx_cy} C {c_x1} {ctx_cy}, {c_x1} {rcy}, {mid_x - 3} {rcy}" '
            f'fill="none" stroke="#dc2626" stroke-width="1.8" stroke-dasharray="6,4" marker-end="url(#adr-rej-{tok})"/>'
        )
        elems.append(
            f'<g class="adr-rejected">'
            f'<title>否决备选: {_esc_disp(alt.get("option", ""))} | {_esc_disp(alt.get("reason", ""))}</title>'
            f'<rect x="{mid_x}" y="{cur_y}" width="{mid_w}" height="{rh}" rx="8" fill="#fef2f2" stroke="#dc2626" stroke-width="1.6" stroke-dasharray="6,4"/>'
            f'<circle cx="{mid_x + 22}" cy="{cur_y + 18}" r="8" fill="#dc2626"/>'
            f'<path d="M {mid_x + 18} {cur_y + 14} L {mid_x + 26} {cur_y + 22} M {mid_x + 26} {cur_y + 14} L {mid_x + 18} {cur_y + 22}" fill="none" stroke="#ffffff" stroke-width="1.8" stroke-linecap="round"/>'
            f'<text x="{mid_x + 36}" y="{cur_y + 22}" font-size="10.5" font-weight="800" fill="#b91c1c">REJECTED · 淘汰方案</text>'
            + _svg_text_lines(mid_x + 14, cur_y + 40, opt_lines, 16, font_size="11.5", font_weight="700", fill="#7f1d1d")
            + _svg_text_lines(mid_x + 14, cur_y + 42 + len(opt_lines) * 16, rsn_lines, 15, font_size="10.5", fill="#475569")
            + "</g>"
        )
        cur_y += rh + mid_gap

    elems.append(
        f'<g class="adr-tradeoff">'
        f'<title>权衡取舍: {_esc_disp(adr.get("tradeoff", ""))}</title>'
        f'<rect x="{trd_x}" y="{trd_y}" width="{trd_w}" height="{trade_h}" rx="10" fill="#fffbeb" stroke="#d97706" stroke-width="2"/>'
        f'<rect x="{trd_x + 12}" y="{trd_y + 10}" width="118" height="20" rx="4" fill="#fef3c7"/>'
        f'<text x="{trd_x + 71}" y="{trd_y + 24}" text-anchor="middle" font-size="10" font-weight="800" fill="#b45309">TRADEOFF · 权衡</text>'
        + _svg_text_lines(trd_x + 12, trd_y + 46, trade_lines, 16, font_size="11", fill="#1e293b")
        + "</g>"
    )

    defs = (
        "<defs>"
        f'<marker id="adr-ok-{tok}" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#16a34a"/></marker>'
        f'<marker id="adr-rej-{tok}" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#dc2626"/></marker>'
        f'<marker id="adr-trd-{tok}" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#d97706"/></marker>'
        "</defs>"
    )
    return (
        f'<svg id="adr-svg-{_esc(tok)}" data-svg-kind="adr" width="{svg_w}" height="{svg_h}" '
        f'viewBox="0 0 {svg_w} {svg_h}" style="max-width:100%;height:auto" role="img" aria-label="ADR Comparison Flow Diagram">'
        + defs
        + "".join(elems)
        + "</svg>"
    )


def _compute_module_layers(modules: list, edges: list) -> dict:
    mod_ids = [m["id"] for m in modules if isinstance(m, dict) and m.get("id")]
    layers = {mid: 0 for mid in mod_ids}
    active_edges = [
        e for e in edges
        if isinstance(e, dict) and e.get("op") != "remove" and e.get("from") in layers and e.get("to") in layers
    ]
    cap = max(0, len(mod_ids) - 1)
    for _ in range(len(mod_ids)):
        changed = False
        for e in active_edges:
            u, v = e["from"], e["to"]
            if u != v and layers[v] <= layers[u]:
                nxt = min(cap, layers[u] + 1)
                if nxt != layers[v]:
                    layers[v] = nxt
                    changed = True
        if not changed:
            break
    return layers


def _render_architecture_svg(plan: dict, unit: dict = None) -> str:
    """渲染分层拓扑避让连线、端口徽章与 <ellipse> 圆柱真源派生架构图（id="arch-svg" data-svg-kind="architecture"）。"""
    arch = plan.get("architecture") or {}
    modules = [m for m in (arch.get("modules") or []) if isinstance(m, dict) and m.get("id")]
    edges = [e for e in (arch.get("edges") or []) if isinstance(e, dict)]
    forbidden_edges = [e for e in (arch.get("forbidden_edges") or []) if isinstance(e, dict)]
    ownership = [s for s in (arch.get("state_ownership") or []) if isinstance(s, dict)]

    if not modules and not ownership:
        return (
            '<svg id="arch-svg" data-svg-kind="architecture" width="520" height="80" viewBox="0 0 520 80" role="img" aria-label="Architecture Graph">'
            '<text x="20" y="45" fill="#64748b">未声明架构模块</text></svg>'
        )

    states_by_mod = {}
    for st in ownership:
        states_by_mod.setdefault(st.get("owner_module", ""), []).append(st)

    layer_map = _compute_module_layers(modules, edges)
    rows_grouped = []
    by_layer = {}
    for mod in modules:
        by_layer.setdefault(layer_map.get(mod["id"], 0), []).append(mod)
    for lay in sorted(by_layer):
        group = by_layer[lay]
        for start in range(0, len(group), 3):
            rows_grouped.append((lay, group[start:start + 3]))

    max_cols = max((len(r[1]) for r in rows_grouped), default=1)
    box_w, box_h, gap_x, gap_y = 264, 138, 74, 84
    pad_x, pad_y = 32, 34

    coords = {}
    rects = []
    for row_idx, (lay, row_mods) in enumerate(rows_grouped):
        y = pad_y + row_idx * (box_h + gap_y)
        for col_idx, mod in enumerate(row_mods):
            x = pad_x + col_idx * (box_w + gap_x)
            coords[mod["id"]] = (x + box_w // 2, y + box_h // 2, x, y, row_idx, col_idx)
            mid = _esc(mod["id"])
            mop = mod.get("op", "keep")
            op_cls, op_lbl, stroke_col, fill_col, dash = _OP_META.get(mop, _OP_META["keep"])
            mprefix = _esc_disp(mod.get("path_prefix", ""))

            ports = mod.get("ports") or []
            port_badges = []
            px_cur = x + 12
            py_port = y + 54
            for p_idx, p in enumerate(ports[:2]):
                pname = str(p.get("name", ""))[:16]
                is_brk = bool(p.get("breaking"))
                p_bg = "#fee2e2" if is_brk else "#e2e8f0"
                p_fg = "#b91c1c" if is_brk else "#334155"
                p_tag = f"{'*' if is_brk else ''}{pname}"
                pw = min(116, max(54, len(p_tag) * 7 + 14))
                if px_cur + pw > x + box_w - 12:
                    break
                port_badges.append(
                    f'<rect x="{px_cur}" y="{py_port}" width="{pw}" height="18" rx="4" fill="{p_bg}" stroke="{p_fg}" stroke-width="0.8"/>'
                    f'<text x="{px_cur + pw // 2}" y="{py_port + 12}" text-anchor="middle" font-size="9.5" font-weight="700" fill="{p_fg}">{_esc_disp(p_tag)}</text>'
                )
                px_cur += pw + 6
            if len(ports) > 2 and px_cur + 36 <= x + box_w - 10:
                port_badges.append(
                    f'<text x="{px_cur}" y="{py_port + 12}" font-size="9.5" fill="#475569">+{len(ports) - 2}</text>'
                )
            if not port_badges:
                port_badges.append(f'<text x="{x + 12}" y="{py_port + 12}" font-size="10" fill="#64748b">Ports: -</text>')

            mod_states = states_by_mod.get(mod["id"], [])
            st_txt = ", ".join(
                f"{'Authority' if s.get('kind') == 'authority' else 'Projection'}:{s.get('id', '')}"
                for s in mod_states[:2]
            ) or "无绑定状态"
            role_lines = _wrap_text(mod.get("role", ""), max_units=34, max_lines=2)

            rects.append(
                f'<g class="arch-node {op_cls}" data-module="{mid}" onclick="highlightModule(\'{mid}\')" style="cursor:pointer">'
                f'<title>{mid} ({_esc(op_lbl)}) | {_esc_disp(mod.get("role", ""))}</title>'
                f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="10" fill="{fill_col}" stroke="{stroke_col}" stroke-width="2.2" stroke-dasharray="{dash}"/>'
                f'<text x="{x + 12}" y="{y + 22}" font-size="13.5" font-weight="800" fill="#0f172a">{mid}</text>'
                f'<rect x="{x + box_w - 66}" y="{y + 8}" width="54" height="19" rx="4" fill="{stroke_col}"/>'
                f'<text x="{x + box_w - 39}" y="{y + 21}" text-anchor="middle" font-size="10" font-weight="700" fill="#ffffff">{_esc(op_lbl)}</text>'
                f'<text x="{x + 12}" y="{y + 40}" font-size="10.5" font-family="monospace" fill="#475569">{mprefix}</text>'
                + "".join(port_badges)
                + f'<text x="{x + 12}" y="{y + 92}" font-size="10.5" font-weight="600" fill="#0f766e">{_esc_disp(st_txt[:34])}</text>'
                + _svg_text_lines(x + 12, y + 110, role_lines, 13, font_size="9.5", fill="#64748b")
                + "</g>"
            )

    mod_area_w = pad_x + max_cols * box_w + max(0, max_cols - 1) * gap_x + 48
    mod_area_h = pad_y + len(rows_grouped) * box_h + max(0, len(rows_grouped) - 1) * gap_y + 40

    edge_elems = []
    for e_idx, edge in enumerate(edges):
        src, dst = coords.get(edge.get("from")), coords.get(edge.get("to"))
        if not src or not dst:
            continue
        eop = edge.get("op", "keep")
        op_cls, op_lbl, stroke_col, _, dash = _OP_META.get(eop, _OP_META["keep"])
        marker = f"arch-arrow-{eop if eop in _OP_META else 'keep'}"
        sx, sy, s_left, s_top, s_row, s_col = src
        dx, dy, d_left, d_top, d_row, d_col = dst
        offset = ((e_idx % 3) - 1) * 14
        if s_row == d_row:
            if abs(s_col - d_col) > 1:
                x1, y1 = sx, s_top
                x2, y2 = dx, d_top
                arc_h = 42 + (e_idx % 3) * 16
                cx, cy = (x1 + x2) // 2, min(y1, y2) - arc_h
                path_d = f"M {x1} {y1} Q {cx} {cy} {x2} {y2}"
                mx, my = cx, (y1 + cy) // 2
            else:
                x1 = (s_left + box_w) if sx < dx else s_left
                x2 = d_left if sx < dx else (d_left + box_w)
                y1, y2 = sy + offset, dy + offset
                cx, cy = (x1 + x2) // 2, (y1 + y2) // 2 - 10
                path_d = f"M {x1} {y1} Q {cx} {cy} {x2} {y2}"
                mx, my = cx, cy
        else:
            going_down = s_row < d_row
            x1, y1 = sx + offset, (s_top + box_h) if going_down else s_top
            x2, y2 = dx + offset, d_top if going_down else (d_top + box_h)
            bend = 34 if abs(s_col - d_col) > 1 else 0
            cx, cy = (x1 + x2) // 2 + bend, (y1 + y2) // 2
            path_d = f"M {x1} {y1} Q {cx} {cy} {x2} {y2}"
            mx, my = (x1 + 2 * cx + x2) // 4, (y1 + 2 * cy + y2) // 4

        reason = _esc_disp(edge.get("reason", ""))
        edge_elems.append(
            f'<g class="arch-edge {op_cls}" data-from="{_esc(edge["from"])}" data-to="{_esc(edge["to"])}">'
            f'<title>{_esc(op_lbl)}: {_esc(edge["from"])} -&gt; {_esc(edge["to"])} [{_esc_disp(edge.get("contract", ""))}] {reason}</title>'
            f'<path d="{path_d}" fill="none" stroke="{stroke_col}" stroke-width="2.2" stroke-dasharray="{dash}" marker-end="url(#{marker})"/>'
            f'<rect x="{mx - 22}" y="{my - 8}" width="44" height="16" rx="3" fill="#ffffff" stroke="{stroke_col}" stroke-width="1"/>'
            f'<text x="{mx}" y="{my + 3}" text-anchor="middle" font-size="9" font-weight="700" fill="{stroke_col}">{_esc(op_lbl)}</text>'
            "</g>"
        )

    for f_idx, edge in enumerate(forbidden_edges):
        src, dst = coords.get(edge.get("from")), coords.get(edge.get("to"))
        if not src or not dst:
            continue
        sx, sy, s_left, s_top, s_row, _ = src
        dx, dy, d_left, d_top, d_row, _ = dst
        if s_row == d_row:
            x1, y1 = sx, s_top + box_h
            x2, y2 = dx, d_top + box_h
            cx, cy = (x1 + x2) // 2, max(y1, y2) + 38 + (f_idx % 2) * 14
        else:
            x1, y1 = sx - 16, (s_top + box_h) if s_row < d_row else s_top
            x2, y2 = dx - 16, d_top if s_row < d_row else (d_top + box_h)
            cx, cy = (x1 + x2) // 2 - 26, (y1 + y2) // 2
        mx, my = (x1 + 2 * cx + x2) // 4, (y1 + 2 * cy + y2) // 4
        reason = _esc_disp(edge.get("reason", "禁止依赖"))
        edge_elems.append(
            f'<g class="forbid-edge" data-from="{_esc(edge["from"])}" data-to="{_esc(edge["to"])}">'
            f'<title>FORBIDDEN: {_esc(edge["from"])} -X-&gt; {_esc(edge["to"])} ({reason})</title>'
            f'<path d="M {x1} {y1} Q {cx} {cy} {x2} {y2}" fill="none" stroke="#dc2626" stroke-width="2" stroke-dasharray="6,5" marker-end="url(#arch-arrow-forbid)"/>'
            f'<circle cx="{mx}" cy="{my}" r="9" fill="#fee2e2" stroke="#dc2626" stroke-width="1.4"/>'
            f'<text x="{mx}" y="{my + 3.5}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#b91c1c">✕</text>'
            "</g>"
        )

    state_elems = []
    state_links = []
    state_area_w = 0
    state_area_h = 0
    if ownership:
        state_x = mod_area_w + 16
        st_w, st_h, st_gap = 250, 96, 24
        state_area_w = 340
        ordered_states = [s for s in ownership if s.get("kind") == "authority"] + [
            s for s in ownership if s.get("kind") != "authority"
        ]
        state_coords = {}
        state_elems.append(
            f'<rect x="{state_x - 16}" y="14" width="{state_area_w}" height="{max(mod_area_h - 28, len(ordered_states) * (st_h + st_gap) + 52)}" '
            f'rx="12" fill="#f8fafc" stroke="#cbd5e1" stroke-dasharray="5,4"/>'
        )
        state_elems.append(
            f'<text x="{state_x}" y="34" font-size="11.5" font-weight="800" fill="#334155">状态主权真源与派生流向（State Ownership）</text>'
        )
        for idx, st in enumerate(ordered_states):
            sy = 50 + idx * (st_h + st_gap)
            sid = str(st.get("id", ""))
            kind = str(st.get("kind", "projection"))
            sop = st.get("op", "keep")
            _, sop_lbl, _, _, _ = _OP_META.get(sop, _OP_META["keep"])
            carrier_lines = _wrap_text(st.get("carrier", ""), max_units=28, max_lines=1)
            owner_mod = str(st.get("owner_module", ""))
            state_coords[sid] = (state_x, sy, st_w, st_h)

            if kind == "authority":
                rx = st_w // 2
                body_top = sy + 13
                body_bot = sy + st_h - 12
                state_elems.append(
                    f'<g class="state-node state-authority">'
                    f'<title>authority真源 { _esc_disp(sid) } | 载体: {_esc_disp(st.get("carrier", ""))} | 主权模块: {_esc_disp(owner_mod)}</title>'
                    f'<path d="M {state_x} {body_top} L {state_x} {body_bot} A {rx} 11 0 0 0 {state_x + st_w} {body_bot} L {state_x + st_w} {body_top} Z" '
                    f'fill="#f5f3ff" stroke="#6d28d9" stroke-width="2"/>'
                    f'<ellipse cx="{state_x + rx}" cy="{body_top}" rx="{rx}" ry="11" fill="#ede9fe" stroke="#6d28d9" stroke-width="2"/>'
                    f'<rect x="{state_x + 12}" y="{sy + 28}" width="66" height="17" rx="4" fill="#6d28d9"/>'
                    f'<text x="{state_x + 45}" y="{sy + 40}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#ffffff">authority</text>'
                    f'<text x="{state_x + st_w - 12}" y="{sy + 40}" text-anchor="end" font-size="9.5" font-weight="700" fill="#5b21b6">{_esc(sop_lbl)}</text>'
                    f'<text x="{state_x + 12}" y="{sy + 58}" font-size="12" font-weight="800" fill="#1e1b4b">{_esc_disp(sid[:26])}</text>'
                    f'<text x="{state_x + 12}" y="{sy + 75}" font-size="10" font-family="monospace" fill="#4c1d95">{_esc_disp(carrier_lines[0])}</text>'
                    "</g>"
                )
            else:
                rebuilt_hint = _wrap_text(f"主权模块: {owner_mod}", max_units=28, max_lines=1)
                state_elems.append(
                    f'<g class="state-node state-projection">'
                    f'<title>projection投影 {_esc_disp(sid)} | 载体: {_esc_disp(st.get("carrier", ""))} | 派生自: {_esc_disp(st.get("derived_from", ""))}</title>'
                    f'<rect x="{state_x}" y="{sy}" width="{st_w}" height="{st_h}" rx="10" fill="#ecfeff" stroke="#0e7490" stroke-width="1.8" stroke-dasharray="5,3"/>'
                    f'<rect x="{state_x + 12}" y="{sy + 10}" width="72" height="17" rx="4" fill="#0e7490"/>'
                    f'<text x="{state_x + 48}" y="{sy + 22}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#ffffff">projection</text>'
                    f'<text x="{state_x + st_w - 12}" y="{sy + 22}" text-anchor="end" font-size="9.5" font-weight="700" fill="#155e75">{_esc(sop_lbl)}</text>'
                    f'<text x="{state_x + 12}" y="{sy + 45}" font-size="12" font-weight="800" fill="#083344">{_esc_disp(sid[:26])}</text>'
                    f'<text x="{state_x + 12}" y="{sy + 63}" font-size="10" font-family="monospace" fill="#164e63">{_esc_disp(carrier_lines[0])}</text>'
                    f'<text x="{state_x + 12}" y="{sy + 80}" font-size="9.5" fill="#0e7490">{_esc_disp(rebuilt_hint[0])}</text>'
                    "</g>"
                )

            if owner_mod in coords:
                mx, my, m_left, m_top, _, _ = coords[owner_mod]
                m_rx = m_left + box_w
                state_links.append(
                    f'<path d="M {state_x} {sy + st_h // 2} C {state_x - 36} {sy + st_h // 2}, {m_rx + 36} {my}, {m_rx} {my}" '
                    f'fill="none" stroke="#94a3b8" stroke-width="1.4" stroke-dasharray="3,4"/>'
                )

        for d_idx, st in enumerate(ordered_states):
            if st.get("kind") != "projection":
                continue
            dst_box = state_coords.get(str(st.get("id", "")))
            if not dst_box:
                continue
            tokens = re.findall(r"[A-Za-z0-9_-]+", str(st.get("derived_from", "")))
            for t_idx, tok in enumerate(tokens):
                if tok in state_coords and tok != st.get("id"):
                    sx0, sy0, sw0, sh0 = state_coords[tok]
                    x1, y1 = sx0 + sw0, sy0 + sh0 // 2
                    x2, y2 = dst_box[0] + dst_box[2], dst_box[1] + dst_box[3] // 2 + (t_idx % 3 - 1) * 8
                    ctrl_x = max(x1, x2) + 34 + ((d_idx + t_idx) % 3) * 14
                    state_links.append(
                        f'<path d="M {x1} {y1} C {ctrl_x} {y1}, {ctrl_x} {y2}, {x2 + 4} {y2}" '
                        f'fill="none" stroke="#0e7490" stroke-width="2" marker-end="url(#arch-arrow-derive)"/>'
                    )
        state_area_h = 72 + len(ordered_states) * (st_h + st_gap)

    svg_w = mod_area_w + state_area_w + (24 if state_area_w else 0)
    svg_h = max(mod_area_h, state_area_h, 160)

    defs = (
        "<defs>"
        '<marker id="arch-arrow-add" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#16a34a"/></marker>'
        '<marker id="arch-arrow-modify" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#d97706"/></marker>'
        '<marker id="arch-arrow-remove" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#dc2626"/></marker>'
        '<marker id="arch-arrow-keep" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#475569"/></marker>'
        '<marker id="arch-arrow-forbid" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#dc2626"/></marker>'
        '<marker id="arch-arrow-derive" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#0e7490"/></marker>'
        "</defs>"
    )
    return (
        f'<svg id="arch-svg" data-svg-kind="architecture" width="{svg_w}" height="{svg_h}" '
        f'viewBox="0 0 {svg_w} {svg_h}" style="max-width:100%;height:auto" role="img" aria-label="Architecture and State Ownership Diff Graph">'
        + defs
        + "".join(state_elems)
        + "".join(state_links)
        + "".join(edge_elems)
        + "".join(rects)
        + "</svg>"
    )


def _render_sequence_svg(seq: dict, unit: dict = None) -> str:
    """渲染参与者泳道 + 分叉菱形 + Before(红虚线)/After(绿实线) 原生 SVG 时序分叉图（data-svg-kind="sequence"）。"""
    seq = seq if isinstance(seq, dict) else {}
    sid = str(seq.get("id") or "SEQ")
    tok = _sanitize_wo_token(sid)
    fork = seq.get("fork") if isinstance(seq.get("fork"), dict) else {}
    prefix = [s for s in (seq.get("shared_prefix") or []) if isinstance(s, dict)]
    before = [s for s in (fork.get("branch_before") or []) if isinstance(s, dict)]
    after = [s for s in (fork.get("branch_after") or []) if isinstance(s, dict)]
    suffix = [s for s in (seq.get("shared_suffix") or []) if isinstance(s, dict)]

    participants = [str(p) for p in (seq.get("participants") or []) if str(p).strip()]
    for step in prefix + before + after + suffix:
        for role_key in ("from", "to"):
            r = str(step.get(role_key) or "").strip()
            if r and r not in participants:
                participants.append(r)
    if not participants:
        participants = ["Caller", "Target"]

    pad_x = 34
    lane_w = max(195, 840 // max(2, len(participants)))
    svg_w = pad_x * 2 + lane_w * len(participants)
    lane_x = {p: pad_x + idx * lane_w + lane_w // 2 for idx, p in enumerate(participants)}

    y_cursor = 76
    elems = []

    def draw_steps_band(steps: list, band_title: str, bg_fill: str, border_col: str, stroke_col: str, dash: str, marker_id: str):
        nonlocal y_cursor
        step_blocks = []
        band_start = y_cursor
        inner_y = y_cursor + 34
        if not steps:
            step_blocks.append(f'<text x="{pad_x + 14}" y="{inner_y + 16}" font-size="11" fill="#64748b">无步骤</text>')
            inner_y += 30
        for st in steps:
            s_from = str(st.get("from", participants[0]))
            s_to = str(st.get("to", participants[-1]))
            x1 = lane_x.get(s_from, pad_x + 40)
            x2 = lane_x.get(s_to, pad_x + 160)
            msg = str(st.get("action", ""))
            if st.get("note"):
                msg = f"{msg} [{st['note']}]"
            msg_lines = _wrap_text(msg, max_units=46, max_lines=2)
            text_y = inner_y + 12
            arrow_y = text_y + len(msg_lines) * 15 + 6
            if x1 == x2:
                step_blocks.append(
                    f'<path d="M {x1} {arrow_y - 10} L {x1 + 48} {arrow_y - 10} L {x1 + 48} {arrow_y + 6} L {x1 + 4} {arrow_y + 6}" '
                    f'fill="none" stroke="{stroke_col}" stroke-width="2" stroke-dasharray="{dash}" marker-end="url(#{marker_id})"/>'
                )
                tx = x1 + 56
                anchor = "start"
            else:
                adj_x2 = x2 - 4 if x2 > x1 else x2 + 4
                step_blocks.append(
                    f'<line x1="{x1}" y1="{arrow_y}" x2="{adj_x2}" y2="{arrow_y}" '
                    f'stroke="{stroke_col}" stroke-width="2.2" stroke-dasharray="{dash}" marker-end="url(#{marker_id})"/>'
                )
                tx = (x1 + x2) // 2
                anchor = "middle"
            step_blocks.append(
                f'<g><title>{_esc_disp(s_from)} -&gt; {_esc_disp(s_to)}: {_esc_disp(msg)}</title>'
                + _svg_text_lines(tx, text_y, msg_lines, 15, text_anchor=anchor, font_size="11", font_weight="600", fill="#0f172a")
                + "</g>"
            )
            inner_y = arrow_y + 22
        band_h = max(62, inner_y - band_start + 6)
        elems.append(
            f'<rect x="{pad_x - 12}" y="{band_start}" width="{svg_w - (pad_x - 12) * 2}" height="{band_h}" '
            f'rx="8" fill="{bg_fill}" stroke="{border_col}" stroke-width="1.2"/>'
        )
        elems.append(
            f'<text x="{pad_x + 4}" y="{band_start + 20}" font-size="11" font-weight="800" fill="{stroke_col}">{_esc_disp(band_title)}</text>'
        )
        elems.extend(step_blocks)
        y_cursor = band_start + band_h + 14

    draw_steps_band(prefix, "SHARED PREFIX · 共享前置", "#f8fafc", "#cbd5e1", "#334155", "none", f"seq-arr-base-{tok}")

    div_y = y_cursor
    mid_x = svg_w // 2
    div_lines = _wrap_text(fork.get("divergence_point", ""), max_units=50, max_lines=2)
    eq_txt = str(fork.get("equivalence", ""))
    elems.append(
        f'<g class="seq-fork-diamond">'
        f'<title>分叉点: {_esc_disp(fork.get("divergence_point", ""))} ({_esc_disp(eq_txt)})</title>'
        f'<polygon points="{mid_x},{div_y} {mid_x + 74},{div_y + 26} {mid_x},{div_y + 52} {mid_x - 74},{div_y + 26}" '
        f'fill="#fef3c7" stroke="#d97706" stroke-width="2"/>'
        f'<text x="{mid_x}" y="{div_y + 30}" text-anchor="middle" font-size="11" font-weight="800" fill="#92400e">FORK 分叉</text>'
        + _svg_text_lines(mid_x + 88, div_y + 18, div_lines, 15, font_size="11", font_weight="700", fill="#78350f")
        + (f'<text x="{mid_x - 88}" y="{div_y + 30}" text-anchor="end" font-size="10" font-weight="700" fill="#b45309">{_esc_disp(eq_txt)}</text>' if eq_txt else "")
        + "</g>"
    )
    y_cursor = div_y + 66

    draw_steps_band(
        before,
        f"BEFORE（变更前旧路）：{fork.get('guard_before', '')}",
        "#fef2f2",
        "#fca5a5",
        "#dc2626",
        "6,4",
        f"seq-arr-before-{tok}",
    )
    draw_steps_band(
        after,
        f"AFTER（变更后新路）：{fork.get('guard_after', '')}",
        "#f0fdf4",
        "#86efac",
        "#16a34a",
        "none",
        f"seq-arr-after-{tok}",
    )
    draw_steps_band(suffix, "SHARED SUFFIX · 共享收尾", "#f8fafc", "#cbd5e1", "#334155", "none", f"seq-arr-base-{tok}")

    foot_y = y_cursor + 6
    svg_h = foot_y + 52

    lifelines = []
    for p in participants:
        lx = lane_x[p]
        box_w = min(172, lane_w - 20)
        bx = lx - box_w // 2
        lifelines.append(
            f'<line x1="{lx}" y1="54" x2="{lx}" y2="{foot_y}" stroke="#94a3b8" stroke-width="1.5" stroke-dasharray="5,5"/>'
            f'<rect x="{bx}" y="18" width="{box_w}" height="36" rx="8" fill="#0f172a"/>'
            f'<text x="{lx}" y="40" text-anchor="middle" font-size="12" font-weight="700" fill="#ffffff">{_esc_disp(p)}</text>'
            f'<rect x="{bx}" y="{foot_y}" width="{box_w}" height="32" rx="8" fill="#e2e8f0" stroke="#94a3b8"/>'
            f'<text x="{lx}" y="{foot_y + 20}" text-anchor="middle" font-size="11.5" font-weight="700" fill="#334155">{_esc_disp(p)}</text>'
        )

    defs = (
        "<defs>"
        f'<marker id="seq-arr-base-{tok}" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#334155"/></marker>'
        f'<marker id="seq-arr-before-{tok}" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#dc2626"/></marker>'
        f'<marker id="seq-arr-after-{tok}" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#16a34a"/></marker>'
        "</defs>"
    )
    return (
        f'<svg id="seq-svg-{_esc(tok)}" data-svg-kind="sequence" width="{svg_w}" height="{svg_h}" '
        f'viewBox="0 0 {svg_w} {svg_h}" style="max-width:100%;height:auto" role="img" aria-label="Sequence Fork Diagram">'
        + defs
        + "".join(lifelines)
        + "".join(elems)
        + "</svg>"
    )


def _render_state_machine_svg(sm: dict, unit: dict = None) -> str:
    """渲染状态节点 + 差分染色有向转移弧 + DISK/MEM/RETRY 三色胶囊状态机图（data-svg-kind="state_machine"）。"""
    sm = sm if isinstance(sm, dict) else {}
    sm_id = str(sm.get("id") or "SM")
    tok = _sanitize_wo_token(sm_id)
    transitions = [t for t in (sm.get("transitions") or []) if isinstance(t, dict)]

    states = [str(s) for s in (sm.get("states") or []) if str(s).strip()]
    for tr in transitions:
        for sk in ("from_state", "to_state"):
            s = str(tr.get(sk) or "").strip()
            if s and s not in states:
                states.append(s)
    if not states:
        states = ["INIT"]

    cols = min(4, max(1, len(states)))
    node_w, node_h, gap_x, gap_y = 186, 48, 72, 92
    svg_w = max(980, 64 + cols * node_w + max(0, cols - 1) * gap_x)
    pad_x = max(32, (svg_w - (cols * node_w + max(0, cols - 1) * gap_x)) // 2)
    top_pad = 54

    st_coords = {}
    node_elems = []
    for idx, s in enumerate(states):
        col = idx % cols
        row = idx // cols
        x = pad_x + col * (node_w + gap_x)
        y = top_pad + row * (node_h + gap_y)
        st_coords[s] = (x + node_w // 2, y + node_h // 2, x, y)
        is_init = idx == 0
        node_elems.append(
            f'<g class="sm-state-node">'
            f'<rect x="{x}" y="{y}" width="{node_w}" height="{node_h}" rx="14" fill="#f8fafc" stroke="#0f172a" stroke-width="2.2"/>'
            + (f'<circle cx="{x + 16}" cy="{y + node_h // 2}" r="5" fill="#0f172a"/>' if is_init else "")
            + f'<text x="{x + node_w // 2 + (4 if is_init else 0)}" y="{y + 29}" text-anchor="middle" font-size="11.5" font-weight="800" fill="#0f172a">{_esc_disp(s[:22])}</text>'
            + "</g>"
        )

    rows_total = (len(states) + cols - 1) // cols
    arc_zone_bottom = top_pad + rows_total * node_h + max(0, rows_total - 1) * gap_y + 44

    pair_counts = {}
    arc_elems = []
    for t_idx, tr in enumerate(transitions):
        src = st_coords.get(tr.get("from_state", ""))
        dst = st_coords.get(tr.get("to_state", ""))
        if not src or not dst:
            continue
        top = tr.get("op", "keep")
        _, op_lbl, stroke_col, _, dash = _OP_META.get(top, _OP_META["keep"])
        marker = f"sm-arr-{top if top in _OP_META else 'keep'}-{tok}"
        pair = (tr.get("from_state", ""), tr.get("to_state", ""))
        occ = pair_counts.get(pair, 0)
        pair_counts[pair] = occ + 1

        sx, sy, s_left, s_top = src
        dx, dy, d_left, d_top = dst
        if pair[0] == pair[1]:
            x1, y1 = sx - 24, s_top
            x2, y2 = sx + 24, s_top
            loop_h = 36 + occ * 18
            path_d = f"M {x1} {y1} C {x1 - 14} {y1 - loop_h}, {x2 + 14} {y2 - loop_h}, {x2} {y2 - 3}"
            lx, ly = sx, y1 - loop_h + 6
        else:
            going_right = sx <= dx
            x1 = (s_left + node_w) if going_right else s_left
            x2 = d_left if going_right else (d_left + node_w)
            if abs(sx - dx) < 40 and sy != dy:
                x1, x2 = sx, dx
                y1 = (s_top + node_h) if sy < dy else s_top
                y2 = d_top if sy < dy else (d_top + node_h)
            else:
                y1, y2 = sy, dy
            bend = (-26 - occ * 22) if going_right else (26 + occ * 22)
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2 + bend
            path_d = f"M {x1} {y1} Q {cx} {cy} {x2} {y2}"
            lx, ly = (x1 + 2 * cx + x2) // 4, (y1 + 2 * cy + y2) // 4

        tid = str(tr.get("id", f"T{t_idx + 1}"))
        lbl = f"{tid} ({op_lbl})"
        lw = min(170, max(76, len(lbl) * 7 + 14))
        arc_elems.append(
            f'<g class="sm-transition">'
            f'<title>{_esc_disp(tid)}: {_esc_disp(tr.get("from_state", ""))} -&gt; {_esc_disp(tr.get("to_state", ""))} | {_esc_disp(tr.get("event", ""))}</title>'
            f'<path d="{path_d}" fill="none" stroke="{stroke_col}" stroke-width="2.2" stroke-dasharray="{dash}" marker-end="url(#{marker})"/>'
            f'<rect x="{lx - lw // 2}" y="{ly - 10}" width="{lw}" height="18" rx="9" fill="#ffffff" stroke="{stroke_col}" stroke-width="1.3"/>'
            f'<text x="{lx}" y="{ly + 2.5}" text-anchor="middle" font-size="9.5" font-weight="700" fill="{stroke_col}">{_esc_disp(lbl[:24])}</text>'
            "</g>"
        )

    cur_y = arc_zone_bottom
    cap_elems = [
        f'<line x1="24" y1="{cur_y}" x2="{svg_w - 24}" y2="{cur_y}" stroke="#cbd5e1" stroke-dasharray="6,4"/>',
        f'<text x="28" y="{cur_y + 20}" font-size="11" font-weight="800" fill="#334155">FAILURE POST-STATE TRI-CAPSULES（异常后置三态恢复契约）</text>',
    ]
    cur_y += 32

    cap_col_w = (svg_w - 72) // 3
    for t_idx, tr in enumerate(transitions):
        fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
        top = tr.get("op", "keep")
        _, op_lbl, stroke_col, _, _ = _OP_META.get(top, _OP_META["keep"])
        tid = str(tr.get("id", f"T{t_idx + 1}"))
        head_txt = f"{tid} [{op_lbl}]: {tr.get('from_state', '')} -> {tr.get('to_state', '')} | Event: {tr.get('event', '')} | Guard: {tr.get('guard', '')}"
        head_lines = _wrap_text(head_txt, max_units=96, max_lines=2)

        d_lines = _wrap_text(fp.get("disk", "-"), max_units=30, max_lines=3)
        m_lines = _wrap_text(fp.get("memory", "-"), max_units=30, max_lines=3)
        r_lines = _wrap_text(fp.get("retry", "-"), max_units=30, max_lines=3)
        cap_h = max(72, 34 + max(len(d_lines), len(m_lines), len(r_lines)) * 15)
        card_h = 34 + len(head_lines) * 15 + cap_h

        cap_elems.append(
            f'<rect x="24" y="{cur_y}" width="{svg_w - 48}" height="{card_h}" rx="10" fill="#ffffff" stroke="{stroke_col}" stroke-width="1.6"/>'
        )
        cap_elems.append(
            _svg_text_lines(38, cur_y + 22, head_lines, 15, font_size="11", font_weight="700", fill="#0f172a")
        )

        pills_y = cur_y + 26 + len(head_lines) * 15
        tri_specs = (
            ("DISK", fp.get("disk", "-"), d_lines, "#fef2f2", "#dc2626", "#991b1b"),
            ("MEM", fp.get("memory", "-"), m_lines, "#eff6ff", "#2563eb", "#1e40af"),
            ("RETRY", fp.get("retry", "-"), r_lines, "#f0fdf4", "#16a34a", "#166534"),
        )
        for c_idx, (pill_name, full_val, lines_val, bg_c, bd_c, fg_c) in enumerate(tri_specs):
            px = 36 + c_idx * (cap_col_w + 12)
            cap_elems.append(
                f'<g class="sm-failure-capsule">'
                f'<title>{pill_name}: {_esc_disp(full_val)}</title>'
                f'<rect x="{px}" y="{pills_y}" width="{cap_col_w}" height="{cap_h - 10}" rx="8" fill="{bg_c}" stroke="{bd_c}" stroke-width="1.2"/>'
                f'<rect x="{px + 8}" y="{pills_y + 7}" width="52" height="17" rx="8.5" fill="{bd_c}"/>'
                f'<text x="{px + 34}" y="{pills_y + 19}" text-anchor="middle" font-size="9.5" font-weight="800" fill="#ffffff">{pill_name}</text>'
                + _svg_text_lines(px + 10, pills_y + 38, lines_val, 14.5, font_size="10.5", fill=fg_c)
                + "</g>"
            )
        cur_y += card_h + 14

    svg_h = cur_y + 12
    defs = (
        "<defs>"
        f'<marker id="sm-arr-add-{tok}" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#16a34a"/></marker>'
        f'<marker id="sm-arr-modify-{tok}" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#d97706"/></marker>'
        f'<marker id="sm-arr-remove-{tok}" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#dc2626"/></marker>'
        f'<marker id="sm-arr-keep-{tok}" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#475569"/></marker>'
        "</defs>"
    )
    return (
        f'<svg id="sm-svg-{_esc(tok)}" data-svg-kind="state_machine" width="{svg_w}" height="{svg_h}" '
        f'viewBox="0 0 {svg_w} {svg_h}" style="max-width:100%;height:auto" role="img" aria-label="State Machine Transition Diagram">'
        + defs
        + "".join(arc_elems)
        + "".join(node_elems)
        + "".join(cap_elems)
        + "</svg>"
    )


def _render_work_order_dag_svg(orders, plan: dict = None) -> str:
    """渲染按波次分列、台账染色及跨波次有向依赖连线的工单 DAG 图（id="wo-dag-svg" data-svg-kind="work_order_dag"）。"""
    if isinstance(orders, dict):
        orders = compute_work_orders(orders)
    orders = list(orders or [])
    if not orders:
        return (
            '<svg id="wo-dag-svg" data-svg-kind="work_order_dag" width="520" height="80" viewBox="0 0 520 80" role="img" aria-label="Work Order DAG">'
            '<text x="20" y="45" fill="#64748b">无可执行工单</text></svg>'
        )

    by_wave = {}
    for wo in orders:
        by_wave.setdefault(wo["wave"], []).append(wo)
    waves = sorted(by_wave)

    col_w, col_gap = 276, 84
    node_w, node_h, node_gap = 244, 114, 24
    pad_x, pad_y = 24, 24
    max_rows = max(len(by_wave[w]) for w in waves)
    col_h = 56 + max_rows * node_h + max(0, max_rows - 1) * node_gap + 18
    svg_w = pad_x * 2 + len(waves) * col_w + max(0, len(waves) - 1) * col_gap
    svg_h = pad_y * 2 + col_h

    status_style = {
        "done": ("#f0fdf4", "#16a34a", "#15803d", "DONE"),
        "partial": ("#fffbeb", "#d97706", "#b45309", "PARTIAL"),
        "pending": ("#ffffff", "#64748b", "#334155", "PENDING"),
    }

    col_elems = []
    wo_pos = {}
    node_elems = []
    for w_idx, w in enumerate(waves):
        cx = pad_x + w_idx * (col_w + col_gap)
        cy = pad_y
        w_orders = by_wave[w]
        col_elems.append(
            f'<rect x="{cx}" y="{cy}" width="{col_w}" height="{col_h}" rx="10" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.2"/>'
            f'<text x="{cx + 14}" y="{cy + 26}" font-size="12.5" font-weight="800" fill="#0f172a">Wave {w} · 并发宽度 {len(w_orders)}</text>'
        )
        for n_idx, wo in enumerate(w_orders):
            nx = cx + 16
            ny = cy + 44 + n_idx * (node_h + node_gap)
            wid = wo["wo_id"]
            wo_pos[wid] = (nx, ny, node_w, node_h)
            bg_c, bd_c, fg_c, st_lbl = status_style.get(wo["status"], status_style["pending"])
            kind_lbl = f"自动合单 ({len(wo['leaves'])} 叶)" if wo["merged"] else "独立原子单"
            leaves_str = ", ".join(wo["leaves"])
            leaves_lines = _wrap_text(leaves_str, max_units=29, max_lines=2)
            touches_str = f"写面({len(wo['touches'])}): {', '.join(wo['touches'][:2])}"
            if len(wo["touches"]) > 2:
                touches_str += " .."
            touches_lines = _wrap_text(touches_str, max_units=29, max_lines=1)

            node_elems.append(
                f'<g class="wo-dag-node status-{_esc(wo["status"])}" data-wo="{_esc(wid)}" onclick="openDrawer(\'{_esc(wid)}\')" style="cursor:pointer">'
                f'<title>{_esc(wid)} [{st_lbl}] | 叶: {_esc(leaves_str)}</title>'
                f'<rect x="{nx}" y="{ny}" width="{node_w}" height="{node_h}" rx="9" fill="{bg_c}" stroke="{bd_c}" stroke-width="2"/>'
                f'<text x="{nx + 10}" y="{ny + 20}" font-size="11" font-weight="800" fill="#0f172a">{_esc(wid[:20])}</text>'
                f'<rect x="{nx + node_w - 66}" y="{ny + 7}" width="56" height="17" rx="4" fill="{bd_c}"/>'
                f'<text x="{nx + node_w - 38}" y="{ny + 19}" text-anchor="middle" font-size="9" font-weight="800" fill="#ffffff">{st_lbl}</text>'
                f'<text x="{nx + 10}" y="{ny + 38}" font-size="10" font-weight="700" fill="{fg_c}">{_esc(kind_lbl)}</text>'
                + _svg_text_lines(nx + 10, ny + 56, leaves_lines, 15, font_size="10.5", font_weight="600", fill="#1e293b")
                + _svg_text_lines(nx + 10, ny + 96, touches_lines, 13, font_size="9.5", font_family="monospace", fill="#64748b")
                + "</g>"
            )

    edge_elems = []
    for wo in orders:
        dst_box = wo_pos.get(wo["wo_id"])
        if not dst_box:
            continue
        dx, dy, _, dh = dst_box
        for d_idx, pwo_id in enumerate(wo.get("depends_on_wos") or []):
            src_box = wo_pos.get(pwo_id)
            if not src_box:
                continue
            sx, sy, sw, sh = src_box
            x1, y1 = sx + sw, sy + sh // 2 + ((d_idx % 3) - 1) * 8
            x2, y2 = dx - 4, dy + dh // 2 + ((d_idx % 3) - 1) * 8
            mid_x = (x1 + x2) // 2
            edge_elems.append(
                f'<path d="M {x1} {y1} C {mid_x} {y1}, {mid_x} {y2}, {x2} {y2}" '
                f'fill="none" stroke="#2563eb" stroke-width="2" marker-end="url(#wo-dag-arrow)"/>'
            )

    defs = (
        "<defs>"
        '<marker id="wo-dag-arrow" markerWidth="9" markerHeight="9" refX="8" refY="3" orient="auto">'
        '<path d="M0,0 L0,6 L8,3 z" fill="#2563eb"/></marker>'
        "</defs>"
    )
    return (
        f'<svg id="wo-dag-svg" data-svg-kind="work_order_dag" width="{svg_w}" height="{svg_h}" '
        f'viewBox="0 0 {svg_w} {svg_h}" style="max-width:100%;height:auto" role="img" aria-label="Work Order Wave Dependency DAG">'
        + defs
        + "".join(col_elems)
        + "".join(edge_elems)
        + "".join(node_elems)
        + "</svg>"
    )


def _render_unit_toggle_html(unit_id: str, label_text: str) -> str:
    return (
        f'<label class="unit-approve-toggle">'
        f'<input type="checkbox" class="review-check unit-approve" data-unit-id="{_esc(unit_id)}" onchange="updateAckGate()">'
        f'<span>{_esc_disp(label_text)}</span>'
        f'</label>'
    )


def _render_unit_checkpoints_details(unit: dict) -> str:
    if not unit:
        return ""
    cps = unit.get("checkpoints") or []
    rows = "".join(
        f"<li><strong>{_esc_disp(cp.get('title', ''))}</strong>"
        f"<br><small>{_esc_disp(cp.get('detail', ''))} | 承载叶: <code>{_esc_disp(', '.join(cp.get('leaves', [])) or '-')}</code></small></li>"
        for cp in cps
    )
    return (
        f'<p class="unit-hint">{_esc_disp(unit.get("impact_hint", ""))}</p>'
        f'<ul class="unit-cp-list">{rows}</ul>'
    )


def render_html(change_dir, output_path=None) -> tuple:
    """渲染自包含离线交互式五类原生 SVG 图表与原位点批双模签字 LOGICAL_PLAN.html，返回 (rc, lines, html_text)。"""
    cdir = Path(change_dir).resolve()
    lines = []
    if not (cdir / "plan.json").is_file() and not (cdir / "plan.yaml").is_file():
        fail(lines, f"view:未找到 plan.json 或 plan.yaml ({cdir})", "view:计划缺失")
        return 1, lines, ""

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        fail(lines, f"view:计划读取失败 {exc}", "view:计划缺失")
        return 1, lines, ""

    proven = proven_leaves_of(cdir)
    orders = compute_work_orders(plan, proven_set=proven)
    lock_info = lock_status_of(cdir, plan=plan)
    status = lock_info["status"]
    sha = lock_info["current_sha256"]
    ack = lock_info["current_ack_digest"]
    units = plan_ir.derive_review_units(plan)
    unit_by_id = {u["unit_id"]: u for u in units}

    if not units:
        render_units = [{
            "unit_id": "unit:plan:default",
            "kind": "adr",
            "view_id": "view-review",
            "target_id": "unit-default-card",
            "title": "默认方案整体审阅确认",
            "impact_hint": "当前计划无额外增量审阅单元，请确认计划范围与验收契约。",
            "high_risk": False,
            "checkpoint_ids": [],
            "checkpoints": [],
            "leaves": ["-"],
        }]
    else:
        render_units = units

    banner_colors = {
        "UNSIGNED": ("#fef3c7", "#d97706", "待人类在各图右上角原位点批确认并签字锁定（UNSIGNED）"),
        "SIGNED": ("#dcfce7", "#15803d", "签字快照锁有效（双凭证 --sha256 与 --ack 已验证匹配）"),
        "DRIFTED": ("#fee2e2", "#b91c1c", "告警：签字后契约/架构/核心逻辑发生漂移或缺少 --ack 确认（DRIFTED）"),
    }
    bg_col, fg_col, status_desc = banner_colors[status]

    cli_cmds = build_cli_commands(cdir, sha, ack)
    masked_placeholder = f"<尚余 {len(render_units)} 项待勾选解锁>"
    masked_cmds = build_cli_commands(cdir, sha, masked_placeholder)
    masked_sign_cmd = masked_cmds["sign_cmd"]
    sign_cmd_prefix = (
        f"bash {shlex.quote(cli_cmds['validate_sh'])} osmp sign "
        f"{shlex.quote(cli_cmds['change_dir'])} --sha256 {shlex.quote(str(sha))} --ack "
    )

    quotes_html = "".join(
        f'<li><span class="badge">{_esc_disp(q["id"])}</span> {_esc_disp(q["quote"])}</li>'
        for q in plan["symptom"]["user_quotes"]
    )
    ma = plan["symptom"]["must_answer_no"]
    red_rel = plan["symptom"]["anchor_test"]["red_log"]
    red_exists = (cdir / red_rel).is_file()

    jump_chips = []
    for idx, u in enumerate(render_units):
        uid = u["unit_id"]
        vid = u["view_id"]
        tid = u["target_id"]
        risk_cls = " chip-risk" if u.get("high_risk") else ""
        short_lbl = u.get("title", uid)[:18]
        jump_chips.append(
            f'<button type="button" class="jump-chip{risk_cls}" '
            f'data-jump-unit="{_esc(uid)}" data-view-id="{_esc(vid)}" data-target-id="{_esc(tid)}" '
            f'onclick="jumpToUnit(\'{_esc(uid)}\', \'{_esc(vid)}\', \'{_esc(tid)}\')">'
            f'<span class="chip-idx">{idx + 1}</span> {_esc_disp(short_lbl)}'
            f'</button>'
        )

    adr_cards = []
    for adr_idx, adr in enumerate(plan.get("adrs", [])):
        raw_aid = adr.get("id", "")
        aid = str(raw_aid) if isinstance(raw_aid, str) and raw_aid.strip() else f"adr-{adr_idx}"
        uid = f"unit:adr:{aid}"
        unit_obj = unit_by_id.get(uid)
        risk_badge = '<span class="risk-high">HIGH RISK</span>' if adr.get("high_risk") else '<span class="badge">ADR</span>'
        adr_svg = _render_adr_svg(adr, unit=unit_obj)
        toggle_html = _render_unit_toggle_html(uid, f"批准 {aid}")
        rejs = "".join(
            f"<li><strong>否决方案：</strong>{_esc_disp(alt['option'])}<br><small>否决理由：{_esc_disp(alt['reason'])}</small></li>"
            for alt in adr.get("rejected_alternatives", [])
        )
        adr_cards.append(
            f'<div class="diagram-card" id="adr-{_esc(aid)}" data-unit-card="{_esc(uid)}">'
            f'<div class="diagram-head">'
            f'<div>{risk_badge} <strong>{_esc_disp(aid)}: {_esc_disp(adr.get("title", ""))}</strong></div>'
            f'{toggle_html}'
            f'</div>'
            f'<div class="svg-wrap">{adr_svg}</div>'
            f'<details class="card-details"><summary>展开 ADR 决策细则与审阅要点</summary>'
            f'<p><strong>决策：</strong>{_esc_disp(adr.get("decision", ""))}</p>'
            f'<ul>{rejs}</ul>'
            f'<p><small><strong>权衡：</strong>{_esc_disp(adr.get("tradeoff", ""))} | 承载叶：<code>{_esc_disp(", ".join(adr.get("leaves", [])))}</code></small></p>'
            f'{_render_unit_checkpoints_details(unit_obj)}'
            f'</details></div>'
        )

    default_fallback_html = ""
    if not units:
        default_fallback_html = (
            '<div class="diagram-card" id="unit-default-card" data-unit-card="unit:plan:default">'
            '<div class="diagram-head"><strong>计划整体确认</strong>'
            + _render_unit_toggle_html("unit:plan:default", "批准默认计划")
            + '</div></div>'
        )

    contracts_rows = "".join(
        f"<tr>"
        f"<td><strong>{_esc_disp(c['id'])}</strong></td>"
        f"<td><span class='badge'>{_esc_disp(c['kind'])}</span></td>"
        f"<td><code>{_esc_disp(c.get('witness', 'test'))}</code></td>"
        f"<td>{_esc_disp(c.get('title', ''))}<br><small>当 {_esc_disp(c.get('when', ''))} → 则 {_esc_disp(c.get('then', ''))}</small></td>"
        f"<td><code>{_esc_disp(c.get('leaf', '-'))}</code></td>"
        f"</tr>"
        for c in plan["contracts"]
    )

    arch = plan["architecture"]
    arch_unit = unit_by_id.get("unit:architecture:diff")
    arch_svg = _render_architecture_svg(plan, unit=arch_unit)
    arch_toggle = _render_unit_toggle_html("unit:architecture:diff", "批准架构与状态主权增量") if arch_unit else ""

    port_rows = []
    for mod in arch.get("modules", []):
        for port in mod.get("ports", []):
            brk_tag = '<span class="risk-high">BREAKING</span>' if port.get("breaking") else '<span class="badge">compat</span>'
            port_rows.append(
                f"<tr>"
                f"<td><code>{_esc_disp(mod['id'])}</code> {_op_badge_html(mod.get('op', 'keep'))}<br><small><code>{_esc_disp(mod.get('path_prefix', ''))}</code></small></td>"
                f"<td><code>{_esc_disp(port['name'])}</code> {_op_badge_html(port.get('op', 'keep'))} {brk_tag}</td>"
                f"<td><code>{_esc_disp(port['signature'])}</code></td>"
                f"<td><code>{_esc_disp(', '.join(port.get('symbols', [])))}</code></td>"
                f"<td><code>{_esc_disp(', '.join(port.get('leaves', [])) or '-')}</code></td>"
                f"</tr>"
            )

    edge_rows = []
    for edge in arch.get("edges", []):
        edge_rows.append(
            f"<tr>"
            f"<td><code>{_esc_disp(edge['from'])} -&gt; {_esc_disp(edge['to'])}</code></td>"
            f"<td>{_op_badge_html(edge.get('op', 'keep'))}</td>"
            f"<td><code>{_esc_disp(edge.get('contract', ''))}</code></td>"
            f"<td>{_esc_disp(edge.get('reason', ''))}</td>"
            f"<td><code>{_esc_disp(', '.join(edge.get('leaves', [])) or '-')}</code></td>"
            f"</tr>"
        )

    ownership_rows = []
    for st in arch.get("state_ownership", []):
        kind_cls = "kind-authority" if st.get("kind") == "authority" else "kind-projection"
        ownership_rows.append(
            f"<tr>"
            f"<td><strong>{_esc_disp(st['id'])}</strong></td>"
            f"<td><span class='kind-pill {kind_cls}'>{_esc_disp(st['kind'])}</span> {_op_badge_html(st.get('op', 'keep'))}</td>"
            f"<td><code>{_esc_disp(st['carrier'])}</code></td>"
            f"<td><code>{_esc_disp(st['owner_module'])}</code></td>"
            f"<td><small>derived_from: <code>{_esc_disp(st['derived_from'])}</code><br>"
            f"invalidated_by: {_esc_disp(st['invalidated_by'])}<br>"
            f"rebuilt_by: {_esc_disp(st['rebuilt_by'])}</small></td>"
            f"<td><code>{_esc_disp(', '.join(st.get('leaves', [])) or '-')}</code></td>"
            f"</tr>"
        )

    forbid_list = "".join(
        f"<li style='color:#b91c1c'><strong>禁止</strong> <code>{_esc_disp(e['from'])} -X-&gt; {_esc_disp(e['to'])}</code>：{_esc_disp(e.get('reason', ''))}</li>"
        for e in arch.get("forbidden_edges", [])
    ) or "<li>无显式禁止边</li>"

    core_logic = plan["core_logic"]
    seq_cards = []
    for seq_idx, seq in enumerate(core_logic.get("sequences", [])):
        raw_sid = seq.get("id", "")
        sid = str(raw_sid) if isinstance(raw_sid, str) and raw_sid.strip() else f"seq-{seq_idx}"
        uid = f"unit:sequence:{sid}"
        seq_unit = unit_by_id.get(uid)
        seq_svg = _render_sequence_svg(seq, unit=seq_unit)
        seq_toggle = _render_unit_toggle_html(uid, f"批准时序分叉 {sid}")
        fork = seq["fork"]
        prefix_li = "".join(
            f"<li><code>{_esc_disp(s['from'])} -&gt; {_esc_disp(s['to'])}</code>：{_esc_disp(s['action'])}</li>"
            for s in seq.get("shared_prefix", [])
        ) or "<li>无共享前置</li>"
        suffix_li = "".join(
            f"<li><code>{_esc_disp(s['from'])} -&gt; {_esc_disp(s['to'])}</code>：{_esc_disp(s['action'])}</li>"
            for s in seq.get("shared_suffix", [])
        ) or "<li>无共享收尾</li>"
        before_li = "".join(
            f"<li class='flow-before'><code>{_esc_disp(s['from'])} -&gt; {_esc_disp(s['to'])}</code>：{_esc_disp(s['action'])}"
            + (f"<br><small>{_esc_disp(s['note'])}</small>" if s.get("note") else "")
            + "</li>"
            for s in fork.get("branch_before", [])
        )
        after_li = "".join(
            f"<li class='flow-after'><code>{_esc_disp(s['from'])} -&gt; {_esc_disp(s['to'])}</code>：{_esc_disp(s['action'])}"
            + (f"<br><small>{_esc_disp(s['note'])}</small>" if s.get("note") else "")
            + "</li>"
            for s in fork.get("branch_after", [])
        )
        seq_cards.append(
            f'<div class="diagram-card" id="seq-{_esc(sid)}" data-unit-card="{_esc(uid)}">'
            f'<div class="diagram-head">'
            f'<div><span class="badge">SEQUENCE</span> <strong>{_esc_disp(sid)}：{_esc_disp(seq.get("title", ""))}</strong> <span class="badge">{_esc_disp(fork.get("equivalence", ""))}</span></div>'
            f'{seq_toggle}'
            f'</div>'
            f'<div class="svg-wrap">{seq_svg}</div>'
            f'<details class="card-details"><summary>展开时序分叉步骤与审阅要点</summary>'
            f'<p><small>参与者：{_esc_disp(", ".join(seq.get("participants", [])))} | 承载叶：<code>{_esc_disp(", ".join(seq.get("leaves", [])))}</code></small></p>'
            f'<div class="shared-box"><strong>Shared Prefix（共享前置）</strong><ul>{prefix_li}</ul></div>'
            f'<div class="div-point"><strong>分叉点（Divergence Point）：</strong>{_esc_disp(fork["divergence_point"])}</div>'
            f'<div class="flow-grid">'
            f'<div><h5>Before（变更前：{_esc_disp(fork["guard_before"])}）</h5><ul style="padding-left:0">{before_li}</ul></div>'
            f'<div><h5>After（变更后：{_esc_disp(fork["guard_after"])}）</h5><ul style="padding-left:0">{after_li}</ul></div>'
            f'</div>'
            f'<div class="shared-box"><strong>Shared Suffix（共享收尾）</strong><ul>{suffix_li}</ul></div>'
            f'{_render_unit_checkpoints_details(seq_unit)}'
            f'</details></div>'
        )

    sm_cards = []
    for sm_idx, sm in enumerate(core_logic.get("state_machines", [])):
        raw_sm_id = sm.get("id", "")
        sm_id = str(raw_sm_id) if isinstance(raw_sm_id, str) and raw_sm_id.strip() else f"sm-{sm_idx}"
        uid = f"unit:state_machine:{sm_id}"
        sm_unit = unit_by_id.get(uid)
        sm_svg = _render_state_machine_svg(sm, unit=sm_unit)
        sm_toggle = _render_unit_toggle_html(uid, f"批准状态机 {sm_id}") if sm_unit else ""
        inv_li = "".join(f"<li>{_esc_disp(inv)}</li>" for inv in sm.get("invariants", []))
        tr_rows = []
        for tr in sm.get("transitions", []):
            fp = tr["failure_post"]
            tr_rows.append(
                f"<tr>"
                f"<td><code>{_esc_disp(tr['id'])}</code> {_op_badge_html(tr.get('op', 'keep'))}</td>"
                f"<td><code>{_esc_disp(tr['from_state'])} -&gt; {_esc_disp(tr['to_state'])}</code></td>"
                f"<td><strong>Event:</strong> <code>{_esc_disp(tr['event'])}</code><br>"
                f"<strong>Guard:</strong> {_esc_disp(tr['guard'])}<br>"
                f"<strong>Action:</strong> {_esc_disp(tr['action'])}</td>"
                f"<td class='fp-cell'><div class='fp-disk'><strong>disk:</strong> {_esc_disp(fp['disk'])}</div>"
                f"<div class='fp-mem'><strong>memory:</strong> {_esc_disp(fp['memory'])}</div>"
                f"<div class='fp-retry'><strong>retry:</strong> {_esc_disp(fp['retry'])}</div></td>"
                f"<td><code>{_esc_disp(', '.join(tr.get('leaves', [])) or '-')}</code></td>"
                f"</tr>"
            )
        sm_cards.append(
            f'<div class="diagram-card" id="sm-{_esc(sm_id)}" data-unit-card="{_esc(uid)}">'
            f'<div class="diagram-head">'
            f'<div><span class="risk-high">STATE MACHINE</span> <strong>{_esc_disp(sm_id)}：{_esc_disp(sm.get("title", ""))}</strong></div>'
            f'{sm_toggle}'
            f'</div>'
            f'<div class="svg-wrap">{sm_svg}</div>'
            f'<details class="card-details"><summary>展开系统不变量、转移表与异常后置三态明细</summary>'
            f'<p><small>States：<code>{_esc_disp(", ".join(sm.get("states", [])))}</code></small></p>'
            f'<div><strong>Invariants（系统不变量）：</strong><ul>{inv_li}</ul></div>'
            f'<table><thead><tr><th>转移</th><th>迁移</th><th>事件 / 守卫 / 动作</th><th>异常后置三态</th><th>承载叶</th></tr></thead>'
            f'<tbody>{"".join(tr_rows)}</tbody></table>'
            f'{_render_unit_checkpoints_details(sm_unit)}'
            f'</details></div>'
        )

    wo_dag_svg = _render_work_order_dag_svg(orders, plan=plan)

    by_wave = {}
    for wo in orders:
        by_wave.setdefault(wo["wave"], []).append(wo)

    dag_columns = []
    for w in sorted(by_wave):
        cards = []
        for wo in by_wave[w]:
            wid = _esc(wo["wo_id"])
            merge_badge = (
                f"<span class='merge-tag'>自动合单 ({len(wo['leaves'])} 叶共享 {_esc_disp(', '.join(wo['shared_touches']))})</span>"
                if wo["merged"]
                else "<span class='parallel-tag'>独立原子单</span>"
            )
            leaves_chips = "".join(f"<code>{_esc(fid)}</code> " for fid in wo["leaves"])
            cards.append(
                f"<div class='wo-card status-{_esc(wo['status'])}' data-wo='{wid}' onclick=\"openDrawer('{wid}')\">"
                f"<div class='wo-head'><strong>{wid}</strong> <span class='st-pill'>{_esc(wo['status'].upper())}</span></div>"
                f"<div>{merge_badge}</div>"
                f"<div class='wo-leaves'>{leaves_chips}</div>"
                f"<div class='wo-touches'>写面 ({len(wo['touches'])}): {_esc_disp(', '.join(wo['touches'][:3]))}</div>"
                f"</div>"
            )
        dag_columns.append(
            f"<div class='wave-col'><h4>Wave {w}（并发宽度 {len(by_wave[w])}）</h4>" + "".join(cards) + "</div>"
        )

    safe_json = json.dumps(
        _sanitize_json_payload({
            "change": plan["change"],
            "sha": sha,
            "ack": ack,
            "validate_sh": cli_cmds["validate_sh"],
            "change_dir": cli_cmds["change_dir"],
            "review_cmd": cli_cmds["review_cmd"],
            "sign_cmd": cli_cmds["sign_cmd"],
            "step_cmd": cli_cmds["step_cmd"],
            "sign_cmd_prefix": sign_cmd_prefix,
            "total_units": len(render_units),
            "orders": {wo["wo_id"]: wo for wo in orders},
            "modules": arch.get("modules", []),
            "edges": arch.get("edges", []),
            "forbidden_edges": arch.get("forbidden_edges", []),
        }),
        ensure_ascii=False,
    ).replace("</", "<\\/")

    strict_label = "开启 (strict_edges=true)" if arch.get("strict_edges") else "关闭 (strict_edges=false)"

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>逻辑执行计划 - {_esc_disp(plan['change'])}</title>
<style>
  :root {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; background: #f8fafc; }}
  body {{ margin: 0; padding: 0; }}
  .banner {{ padding: 14px 24px; background: {bg_col}; border-bottom: 2px solid {fg_col}; display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; }}
  .banner-status {{ font-weight: 800; color: {fg_col}; font-size: 15px; }}
  .cmd-box {{ font-family: monospace; font-size: 12px; background: rgba(255,255,255,0.92); padding: 8px 12px; border-radius: 6px; border: 1px solid #cbd5e1; max-width: 740px; word-break: break-all; }}
  header {{ padding: 16px 24px 8px; background: #ffffff; border-bottom: 1px solid #e2e8f0; }}
  .tabs {{ display: flex; gap: 8px; margin-top: 12px; flex-wrap: wrap; }}
  .tab-btn {{ padding: 8px 14px; border: 1px solid #cbd5e1; background: #f1f5f9; border-radius: 6px 6px 0 0; cursor: pointer; font-weight: 600; }}
  .tab-btn.active {{ background: #0f172a; color: #ffffff; border-color: #0f172a; }}
  .sticky-progress-bar {{ position: sticky; top: 0; z-index: 40; background: rgba(255,255,255,0.96); backdrop-filter: blur(6px); border-bottom: 1px solid #cbd5e1; padding: 10px 24px; display: flex; align-items: center; gap: 12px; flex-wrap: wrap; box-shadow: 0 2px 8px rgba(15,23,42,0.06); }}
  .progress-stat {{ font-size: 13px; font-weight: 800; color: #0f172a; white-space: nowrap; }}
  .progress-track {{ width: 120px; height: 8px; border-radius: 999px; background: #e2e8f0; overflow: hidden; }}
  .progress-fill {{ height: 100%; width: 0%; background: #16a34a; transition: width 0.2s ease; }}
  .jump-chips {{ display: flex; gap: 6px; flex-wrap: wrap; flex: 1; }}
  .jump-chip {{ display: inline-flex; align-items: center; gap: 5px; padding: 4px 10px; border-radius: 999px; border: 1px solid #cbd5e1; background: #f8fafc; color: #334155; font-size: 11.5px; font-weight: 600; cursor: pointer; }}
  .jump-chip.chip-risk {{ border-color: #fca5a5; background: #fef2f2; color: #991b1b; }}
  .jump-chip.approved {{ border-color: #16a34a; background: #dcfce7; color: #166534; }}
  .chip-idx {{ display: inline-block; min-width: 16px; height: 16px; line-height: 16px; text-align: center; border-radius: 50%; background: #0f172a; color: #ffffff; font-size: 10px; }}
  .jump-chip.approved .chip-idx {{ background: #16a34a; }}
  .btn-jump-next {{ padding: 5px 10px; border-radius: 6px; border: 1px solid #2563eb; background: #eff6ff; color: #1d4ed8; font-size: 12px; font-weight: 700; cursor: pointer; }}
  main {{ padding: 18px 24px; max-width: 1380px; }}
  .view-panel {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 18px 20px; margin-bottom: 20px; }}
  .hidden {{ display: none !important; }}
  .diagram-card {{ border: 1px solid #cbd5e1; border-radius: 10px; padding: 14px 16px; margin-bottom: 16px; background: #ffffff; transition: box-shadow 0.2s, border-color 0.2s; }}
  .diagram-card.jump-highlight {{ border-color: #2563eb; box-shadow: 0 0 0 3px rgba(37,99,235,0.28); }}
  .diagram-card.unit-approved {{ border-color: #16a34a; background: #fafffb; }}
  .diagram-head {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }}
  .unit-approve-toggle {{ display: inline-flex; align-items: center; gap: 7px; padding: 6px 12px; border-radius: 999px; border: 1.5px solid #0f172a; background: #f8fafc; font-size: 12.5px; font-weight: 700; cursor: pointer; user-select: none; }}
  .unit-approve-toggle:has(input:checked) {{ background: #dcfce7; border-color: #16a34a; color: #15803d; }}
  .unit-approve {{ transform: scale(1.18); cursor: pointer; accent-color: #16a34a; }}
  .svg-wrap {{ overflow-x: auto; padding: 4px 0; }}
  details.card-details {{ margin-top: 10px; border-top: 1px dashed #e2e8f0; padding-top: 8px; }}
  details.card-details > summary {{ cursor: pointer; font-size: 12.5px; font-weight: 700; color: #334155; padding: 4px 0; }}
  .unit-hint {{ font-size: 12.5px; color: #475569; background: #f8fafc; padding: 8px 10px; border-radius: 6px; }}
  .unit-cp-list {{ margin: 8px 0; padding-left: 18px; font-size: 12.5px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 10px; }}
  th, td {{ border: 1px solid #e2e8f0; padding: 8px 10px; text-align: left; vertical-align: top; }}
  th {{ background: #f1f5f9; }}
  .badge {{ display: inline-block; padding: 2px 7px; border-radius: 4px; background: #e2e8f0; font-size: 11px; font-weight: 700; }}
  .risk-high {{ display: inline-block; padding: 2px 7px; border-radius: 4px; background: #fee2e2; color: #b91c1c; border: 1px solid #fca5a5; font-size: 11px; font-weight: 800; }}
  .op-badge {{ display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 11px; font-weight: 700; font-family: monospace; }}
  .op-add {{ background: #dcfce7; color: #15803d; border: 1px solid #86efac; }}
  .op-modify {{ background: #fef3c7; color: #b45309; border: 1px solid #fcd34d; }}
  .op-remove {{ background: #fee2e2; color: #b91c1c; border: 1px solid #fca5a5; }}
  .op-keep {{ background: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; }}
  .kind-pill {{ display: inline-block; padding: 2px 7px; border-radius: 4px; font-size: 11px; font-weight: 700; }}
  .kind-authority {{ background: #ede9fe; color: #6d28d9; }}
  .kind-projection {{ background: #cffafe; color: #0e7490; }}
  .review-box {{ border: 2px solid #0f172a; border-radius: 10px; padding: 14px 16px; margin-top: 14px; background: #f8fafc; }}
  .live-badge {{ display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 700; background: #e2e8f0; color: #334155; }}
  .live-badge.online {{ background: #dcfce7; color: #15803d; border: 1px solid #86efac; }}
  .sign-gate {{ margin-top: 10px; padding: 12px 14px; border-radius: 8px; background: #0f172a; color: #f8fafc; }}
  .sign-gate code {{ display: block; font-size: 12px; word-break: break-all; margin-bottom: 10px; color: #fde68a; }}
  .btn-row {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .sign-gate button {{ padding: 7px 13px; border-radius: 6px; border: none; font-weight: 700; cursor: pointer; background: #22c55e; color: #052e16; font-size: 12.5px; }}
  .sign-gate button.btn-secondary {{ background: #e2e8f0; color: #0f172a; }}
  .sign-gate button.btn-live {{ background: #38bdf8; color: #082f49; }}
  .sign-gate button:disabled {{ background: #475569; color: #cbd5e1; cursor: not-allowed; }}
  #live-sign-feedback {{ margin-top: 10px; font-size: 12.5px; padding: 8px 10px; border-radius: 6px; display: none; }}
  #live-sign-feedback.ok {{ display: block; background: #dcfce7; color: #15803d; border: 1px solid #86efac; }}
  #live-sign-feedback.err {{ display: block; background: #fee2e2; color: #b91c1c; border: 1px solid #fca5a5; }}
  .shared-box {{ background: #f8fafc; border: 1px dashed #94a3b8; border-radius: 6px; padding: 8px 12px; margin: 8px 0; }}
  .div-point {{ background: #fef3c7; border-left: 4px solid #d97706; padding: 8px 12px; border-radius: 4px; margin: 8px 0; }}
  .flow-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
  .flow-before {{ background: #fef2f2; border-left: 4px solid #ef4444; padding: 8px 12px; margin-bottom: 8px; list-style: none; border-radius: 4px; }}
  .flow-after {{ background: #f0fdf4; border-left: 4px solid #22c55e; padding: 8px 12px; margin-bottom: 8px; list-style: none; border-radius: 4px; }}
  .fp-cell div {{ padding: 3px 6px; border-radius: 4px; margin-bottom: 4px; font-size: 12px; }}
  .fp-disk {{ background: #fef2f2; border-left: 3px solid #dc2626; }}
  .fp-mem {{ background: #eff6ff; border-left: 3px solid #2563eb; }}
  .fp-retry {{ background: #f0fdf4; border-left: 3px solid #16a34a; }}
  .dag-grid {{ display: flex; gap: 16px; overflow-x: auto; padding-bottom: 10px; }}
  .wave-col {{ min-width: 280px; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px; }}
  .wo-card {{ background: #ffffff; border: 2px solid #94a3b8; border-radius: 8px; padding: 12px; margin-bottom: 12px; cursor: pointer; transition: transform 0.1s; }}
  .wo-card:hover {{ transform: translateY(-2px); border-color: #2563eb; }}
  .wo-card.status-done {{ border-color: #16a34a; background: #f0fdf4; }}
  .wo-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; font-size: 13px; }}
  .merge-tag {{ display: inline-block; background: #dbeafe; color: #1d4ed8; font-size: 11px; padding: 2px 6px; border-radius: 4px; font-weight: 600; margin-bottom: 6px; }}
  .parallel-tag {{ display: inline-block; background: #f1f5f9; color: #475569; font-size: 11px; padding: 2px 6px; border-radius: 4px; margin-bottom: 6px; }}
  .wo-touches {{ font-size: 11px; color: #64748b; margin-top: 6px; font-family: monospace; }}
  #wo-drawer {{ position: fixed; top: 0; right: 0; width: 420px; height: 100vh; background: #ffffff; box-shadow: -4px 0 18px rgba(15,23,42,0.16); padding: 20px; overflow-y: auto; z-index: 50; border-left: 1px solid #cbd5e1; }}
  #wo-drawer.closed {{ display: none; }}
</style>
</head>
<body>
<div class="banner" id="lock-banner">
  <div>
    <div class="banner-status" id="banner-status-text">Banner: {status} — {status_desc}</div>
    <div style="font-size:12px;margin-top:4px">semantic_sha256: <code>{sha}</code></div>
  </div>
  <div class="cmd-box" id="banner-sign-cmd">{_esc(masked_sign_cmd)}</div>
</div>
<header>
  <h2 style="margin:0">逻辑执行计划：{_esc_disp(plan['change'])}</h2>
  <p style="margin:6px 0 0;color:#475569;font-size:14px">{_esc_disp(plan['why'])}（已证叶 {len(proven)} / {sum(len(d['leaves']) for d in plan['domains'])}）</p>
  <div class="tabs">
    <button class="tab-btn active" data-view-tab="all" onclick="switchView('all', this)">全览模式</button>
    <button class="tab-btn" data-view-tab="view-review" onclick="switchView('view-review', this)">1. ADR 与双模签字台</button>
    <button class="tab-btn" data-view-tab="view-architecture" onclick="switchView('view-architecture', this)">2. 架构与状态主权 Diff</button>
    <button class="tab-btn" data-view-tab="view-logic" onclick="switchView('view-logic', this)">3. 核心逻辑分叉与转移三态</button>
    <button class="tab-btn" data-view-tab="view-dag" onclick="switchView('view-dag', this)">4. 实施工单 DAG</button>
  </div>
</header>
<div class="sticky-progress-bar" id="progress-jump-bar">
  <span class="progress-stat">已批 <span id="checked-count">0</span> / <span id="total-count">{len(render_units)}</span> 单元</span>
  <div class="progress-track"><div class="progress-fill" id="progress-fill"></div></div>
  <div class="jump-chips">{''.join(jump_chips)}</div>
  <button type="button" class="btn-jump-next" onclick="jumpNextPending()">跳至下一未批单元</button>
</div>
<main>
  <section id="view-review" class="view-panel">
    <h3>视图 1：Why、ADR 对比流图与图上原位双模签字台</h3>
    <ul>{quotes_html}</ul>
    <p><strong>首日直译红锚</strong>：<code>{_esc_disp(plan['symptom']['anchor_test']['command'])}</code>
       （红日志 <code>{_esc_disp(red_rel)}</code>：{"已在档" if red_exists else "待采证"}）</p>
    <p><strong>必答一问</strong>：{_esc_disp(ma['question'])}<br><strong>回答</strong>：{_esc_disp(ma['answer'])}</p>
    <h4>ADR 方案对比流图（请在各图右上角原位勾选批准）</h4>
    {''.join(adr_cards)}
    {default_fallback_html}
    <div class="review-box" id="review-checklist">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
        <h4 style="margin:0">双模直签与离线命令控制面板（当前进度 <span id="panel-checked-count">0</span> / {len(render_units)}）</h4>
        <span class="live-badge" id="live-mode-badge">静态离线模式（支持一键复制命令 / Agent 回执）</span>
      </div>
      <div class="sign-gate">
        <code id="ack-sign-cmd">{_esc(masked_sign_cmd)}</code>
        <div class="btn-row">
          <button type="button" id="live-sign-btn" class="btn-live hidden" disabled onclick="submitLiveSign()">勾选全部 {len(render_units)} 单元后一键批准签字</button>
          <button type="button" id="copy-review-btn" class="btn-secondary" onclick="copyReviewCmd()">复制一键审阅命令（osmp review）</button>
          <button type="button" id="copy-sign-btn" disabled onclick="copySignCmd()">复制解锁签字命令（osmp sign）</button>
          <button type="button" id="copy-receipt-btn" class="btn-secondary" disabled onclick="copyAgentReceipt()">复制 Agent 回执</button>
        </div>
        <div id="live-sign-feedback"></div>
      </div>
    </div>
    <details class="card-details">
      <summary>展开契约清单表（{len(plan['contracts'])} 条）</summary>
      <table>
        <thead><tr><th>ID</th><th>类型</th><th>见证</th><th>契约条件与承诺</th><th>承载叶</th></tr></thead>
        <tbody>{contracts_rows}</tbody>
      </table>
    </details>
  </section>

  <section id="view-architecture" class="view-panel">
    <div class="diagram-head">
      <div>
        <h3 style="margin:0">视图 2：分层架构与状态主权真源派生图（点击模块高亮 1 跳爆炸半径）</h3>
        <small>边界闭合模式：<strong>{_esc_disp(strict_label)}</strong> | 图例：{_op_badge_html('add')} {_op_badge_html('modify')} {_op_badge_html('remove')} {_op_badge_html('keep')} <button type="button" onclick="resetHighlight()" style="margin-left:8px;cursor:pointer">重置高亮</button></small>
      </div>
      {arch_toggle}
    </div>
    <div class="svg-wrap" id="arch-svg-wrap">{arch_svg}</div>
    <details class="card-details">
      <summary>展开模块端口契约、依赖边、状态主权表与人话审阅要点</summary>
      {_render_unit_checkpoints_details(arch_unit)}
      <h4>模块端口契约增量</h4>
      <table>
        <thead><tr><th>模块 (Op)</th><th>端口 (Op / Breaking)</th><th>签名</th><th>公开符号</th><th>承载叶</th></tr></thead>
        <tbody>{''.join(port_rows)}</tbody>
      </table>
      <h4>依赖边增量</h4>
      <table>
        <thead><tr><th>依赖边</th><th>Op</th><th>契约</th><th>理由</th><th>承载叶</th></tr></thead>
        <tbody>{''.join(edge_rows) or '<tr><td colspan="5">无跨模块边</td></tr>'}</tbody>
      </table>
      <h4>状态主权表（Authority / Projection）</h4>
      <table>
        <thead><tr><th>状态 ID</th><th>主权分类 &amp; Op</th><th>载体</th><th>承载模块</th><th>派生与重建链路</th><th>承载叶</th></tr></thead>
        <tbody>{''.join(ownership_rows)}</tbody>
      </table>
      <h4>禁止依赖边</h4>
      <ul>{forbid_list}</ul>
    </details>
  </section>

  <section id="view-logic" class="view-panel">
    <h3>视图 3：双核心逻辑原生 SVG 图（时序分叉泳道图 + 状态机转移三色胶囊图）</h3>
    {''.join(seq_cards)}
    {''.join(sm_cards)}
  </section>

  <section id="view-dag" class="view-panel">
    <h3>视图 4：跨波次工单依赖 DAG（点击工单节点下钻叶与三锚明细）</h3>
    <div class="svg-wrap">{wo_dag_svg}</div>
    <details class="card-details">
      <summary>展开按波次分组的工单明细卡片（{len(orders)} 张工单）</summary>
      <div class="dag-grid">{''.join(dag_columns)}</div>
    </details>
  </section>
</main>

<aside id="wo-drawer" class="closed">
  <button type="button" onclick="closeDrawer()" style="float:right;cursor:pointer">关闭 ✕</button>
  <h3 id="drawer-title">工单明细</h3>
  <div id="drawer-body"></div>
</aside>

<script>
const PLAN_DATA = {safe_json};
let activeModule = null;
function switchView(target, btn) {{
  document.querySelectorAll('.tab-btn').forEach(b => {{
    b.classList.toggle('active', b.dataset.viewTab === target || b === btn);
  }});
  document.querySelectorAll('.view-panel').forEach(sec => {{
    if (target === 'all' || sec.id === target) sec.classList.remove('hidden');
    else sec.classList.add('hidden');
  }});
}}
function escHtml(s) {{
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}
function shSingleQuote(s) {{
  return "'" + String(s).replace(/'/g, "'\\\\''") + "'";
}}
function copyTextWithFallback(text, btn) {{
  const markCopied = () => {{
    if (!btn) return;
    const orig = btn.dataset.origLabel || btn.textContent;
    btn.dataset.origLabel = orig;
    btn.textContent = '已复制';
    setTimeout(() => {{ btn.textContent = orig; }}, 1600);
  }};
  const fallbackCopy = () => {{
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    ta.style.top = '0';
    document.body.appendChild(ta);
    ta.select();
    try {{ document.execCommand('copy'); }} catch (e) {{}}
    document.body.removeChild(ta);
    markCopied();
  }};
  if (navigator.clipboard && navigator.clipboard.writeText) {{
    navigator.clipboard.writeText(text).then(markCopied, fallbackCopy);
  }} else {{
    fallbackCopy();
  }}
}}
function jumpToUnit(unitId, viewId, targetId) {{
  const sec = document.getElementById(viewId);
  if (sec && sec.classList.contains('hidden')) {{
    const tab = document.querySelector('.tab-btn[data-view-tab="' + viewId + '"]');
    switchView(viewId, tab);
  }}
  const el = document.getElementById(targetId) || document.querySelector('[data-unit-card="' + unitId + '"]');
  if (el) {{
    const card = el.closest('.diagram-card') || el;
    card.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
    card.classList.add('jump-highlight');
    setTimeout(() => card.classList.remove('jump-highlight'), 1800);
  }}
}}
function jumpNextPending() {{
  const pending = document.querySelector('.unit-approve:not(:checked)');
  if (!pending) return;
  const uid = pending.dataset.unitId;
  const chip = document.querySelector('.jump-chip[data-jump-unit="' + uid + '"]');
  if (chip) {{
    jumpToUnit(uid, chip.dataset.viewId, chip.dataset.targetId);
  }}
}}
function detectLiveReview() {{
  const live = window.__OSMP_LIVE_REVIEW__;
  if (live && live.token) {{
    const badge = document.getElementById('live-mode-badge');
    if (badge) {{
      badge.textContent = '在线直签模式已就绪（127.0.0.1 会话令牌已注入）';
      badge.classList.add('online');
    }}
    const liveBtn = document.getElementById('live-sign-btn');
    if (liveBtn) liveBtn.classList.remove('hidden');
  }}
  return live && live.token ? live : null;
}}
function updateAckGate() {{
  const boxes = Array.from(document.querySelectorAll('.unit-approve'));
  const checkedBoxes = boxes.filter(b => b.checked);
  const checked = checkedBoxes.length;
  const total = boxes.length;
  document.getElementById('checked-count').textContent = String(checked);
  const panelCount = document.getElementById('panel-checked-count');
  if (panelCount) panelCount.textContent = String(checked);
  const fill = document.getElementById('progress-fill');
  if (fill) fill.style.width = total > 0 ? Math.round((checked * 100) / total) + '%' : '0%';

  boxes.forEach(b => {{
    const uid = b.dataset.unitId;
    const chip = document.querySelector('.jump-chip[data-jump-unit="' + uid + '"]');
    if (chip) chip.classList.toggle('approved', b.checked);
    const card = b.closest('.diagram-card');
    if (card) card.classList.toggle('unit-approved', b.checked);
  }});

  const cmdEl = document.getElementById('ack-sign-cmd');
  const bannerEl = document.getElementById('banner-sign-cmd');
  const signBtn = document.getElementById('copy-sign-btn');
  const receiptBtn = document.getElementById('copy-receipt-btn');
  const liveBtn = document.getElementById('live-sign-btn');
  const live = detectLiveReview();
  const allApproved = checked === total && total > 0;

  if (allApproved) {{
    cmdEl.textContent = PLAN_DATA.sign_cmd;
    bannerEl.textContent = PLAN_DATA.sign_cmd;
    signBtn.disabled = false;
    signBtn.textContent = '复制解锁签字命令（osmp sign）';
    receiptBtn.disabled = false;
    if (liveBtn && live) {{
      liveBtn.disabled = false;
      liveBtn.textContent = '一键批准签字';
    }}
  }} else {{
    const remain = total - checked;
    const masked = PLAN_DATA.sign_cmd_prefix + shSingleQuote('<尚余 ' + remain + ' 项待勾选解锁>');
    cmdEl.textContent = masked;
    bannerEl.textContent = masked;
    signBtn.disabled = true;
    signBtn.textContent = '勾选全部 ' + total + ' 单元后解锁签字命令';
    receiptBtn.disabled = true;
    if (liveBtn) {{
      liveBtn.disabled = true;
      liveBtn.textContent = '勾选全部 ' + total + ' 单元后一键批准签字';
    }}
  }}
}}
function copyReviewCmd() {{
  copyTextWithFallback(PLAN_DATA.review_cmd, document.getElementById('copy-review-btn'));
}}
function copySignCmd() {{
  const text = document.getElementById('ack-sign-cmd').textContent;
  copyTextWithFallback(text, document.getElementById('copy-sign-btn'));
}}
function copyAgentReceipt() {{
  const approvedUnits = Array.from(document.querySelectorAll('.unit-approve:checked')).map(b => b.dataset.unitId);
  const receipt = [
    'OSMP_HUMAN_REVIEW_APPROVED',
    'change: ' + PLAN_DATA.change,
    'sha256: ' + PLAN_DATA.sha,
    'ack: ' + PLAN_DATA.ack,
    'approved_units: ' + approvedUnits.join(', '),
    'sign_cmd: ' + PLAN_DATA.sign_cmd
  ].join('\\n');
  copyTextWithFallback(receipt, document.getElementById('copy-receipt-btn'));
}}
async function submitLiveSign() {{
  const live = detectLiveReview();
  const fb = document.getElementById('live-sign-feedback');
  if (!live) return;
  const approvedUnits = Array.from(document.querySelectorAll('.unit-approve:checked')).map(b => b.dataset.unitId);
  const liveBtn = document.getElementById('live-sign-btn');
  liveBtn.disabled = true;
  try {{
    const resp = await fetch(live.signUrl || '/api/sign', {{
      method: 'POST',
      headers: {{
        'Content-Type': 'application/json; charset=utf-8',
        'X-OSMP-Token': live.token
      }},
      body: JSON.stringify({{
        token: live.token,
        sha256: PLAN_DATA.sha,
        ack: PLAN_DATA.ack,
        approved_units: approvedUnits
      }})
    }});
    const data = await resp.json().catch(() => ({{}}));
    if (resp.ok && data && data.ok && data.status === 'SIGNED') {{
      const banner = document.getElementById('lock-banner');
      const statusEl = document.getElementById('banner-status-text');
      if (banner) {{
        banner.style.background = '#dcfce7';
        banner.style.borderBottomColor = '#15803d';
      }}
      if (statusEl) {{
        statusEl.style.color = '#15803d';
        statusEl.textContent = 'Banner: SIGNED — 签字快照锁有效（127.0.0.1 在线一键直签完成）';
      }}
      if (fb) {{
        fb.className = 'ok';
        fb.textContent = '在线直签成功（HTTP 200 · SIGNED）：已写入 .osmp/plan.lock.json。';
      }}
      liveBtn.textContent = '已完成签字（SIGNED）';
    }} else {{
      const diag = []
        .concat(data.errors || [])
        .concat(data.diagnosis || [])
        .concat(data.message ? [data.message] : [])
        .concat(data.error ? [data.error] : []);
      if (fb) {{
        fb.className = 'err';
        fb.textContent = '直签被拦截（HTTP ' + resp.status + '）：' + (diag.join(' | ') || JSON.stringify(data));
      }}
      liveBtn.disabled = false;
    }}
  }} catch (err) {{
    if (fb) {{
      fb.className = 'err';
      fb.textContent = '直签请求异常：' + String(err);
    }}
    liveBtn.disabled = false;
  }}
}}
function openDrawer(woId) {{
  const wo = PLAN_DATA.orders[woId];
  if (!wo) return;
  document.getElementById('drawer-title').textContent = wo.wo_id + ' (' + wo.status.toUpperCase() + ')';
  let html = '<p><strong>写面白名单：</strong><br><code>' + wo.touches.map(escHtml).join('</code>, <code>') + '</code></p>';
  if (wo.shared_touches.length) {{
    html += '<p><strong>合单共享文件：</strong><code>' + wo.shared_touches.map(escHtml).join(', ') + '</code></p>';
  }}
  wo.leaf_details.forEach(lf => {{
    html += '<hr><h4>' + escHtml(lf.full_id) + '</h4><p>' + escHtml(lf.goal) + '</p>';
    html += '<p><small>症状溯源: ' + escHtml(lf.symptom_ids.join(', ')) + '</small></p>';
    html += '<p><small>正锚: <code>' + escHtml(lf.anchors.pos.join(', ')) + '</code><br>';
    html += '负锚: <code>' + escHtml(lf.anchors.neg.join(', ')) + '</code><br>';
    html += '消费者锚: <code>' + escHtml(lf.anchors.consumer) + '</code></small></p>';
    html += '<pre style="white-space:pre-wrap;font-size:11px;background:#f1f5f9;padding:8px;border-radius:6px">' + escHtml(lf.verify) + '</pre>';
  }});
  document.getElementById('drawer-body').innerHTML = html;
  document.getElementById('wo-drawer').classList.remove('closed');
}}
function closeDrawer() {{ document.getElementById('wo-drawer').classList.add('closed'); }}
function resetHighlight() {{
  activeModule = null;
  document.querySelectorAll('.arch-node, .arch-edge, .forbid-edge').forEach(el => {{ el.style.opacity = '1'; }});
  document.querySelectorAll('.wo-card, .wo-dag-node').forEach(card => {{ card.style.outline = 'none'; }});
}}
function highlightModule(modId) {{
  if (activeModule === modId) {{
    resetHighlight();
    return;
  }}
  activeModule = modId;
  const neighbors = new Set([modId]);
  PLAN_DATA.edges.concat(PLAN_DATA.forbidden_edges).forEach(e => {{
    if (e.from === modId) neighbors.add(e.to);
    if (e.to === modId) neighbors.add(e.from);
  }});
  document.querySelectorAll('.arch-node').forEach(node => {{
    node.style.opacity = neighbors.has(node.dataset.module) ? '1' : '0.25';
  }});
  document.querySelectorAll('.arch-edge, .forbid-edge').forEach(edge => {{
    const hit = edge.dataset.from === modId || edge.dataset.to === modId;
    edge.style.opacity = hit ? '1' : '0.2';
  }});
  const mod = PLAN_DATA.modules.find(m => m.id === modId);
  if (!mod) return;
  document.querySelectorAll('.wo-card, .wo-dag-node').forEach(card => {{
    const wo = PLAN_DATA.orders[card.dataset.wo];
    const hit = wo && wo.touches.some(t => t.startsWith(mod.path_prefix) || mod.path_prefix.startsWith(t));
    card.style.outline = hit ? '3px solid #2563eb' : 'none';
  }});
}}
detectLiveReview();
updateAckGate();
</script>
</body>
</html>
"""
    target = Path(output_path) if output_path else (cdir / "LOGICAL_PLAN.html")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(doc, encoding="utf-8")
    ok(lines, f"view:已生成离线交互式逻辑计划 {target.name} ({status})", "view:渲染成功")
    return 0, lines, doc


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
