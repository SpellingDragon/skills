#!/usr/bin/env python3
"""离线自包含交互式逻辑执行计划渲染器（⚙ logical_view）。

架构约束：仅依赖标准库、plan_ir、leaf（只读台账）与 verdict；零外部 CDN 脚本/样式；严禁反向导入 osmp 或 plan_compile。
"""
import html
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import leaf  # noqa: E402
import plan_ir  # noqa: E402
from verdict import fail, ok  # noqa: E402


def _esc(text) -> str:
    return html.escape(str(text if text is not None else ""), quote=True)


def _sanitize_wo_token(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", text)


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


def group_touch_components(leaf_records: list, proven_set=None) -> list:
    """对一组候选叶按 T(u) ∩ T(v) != ∅ 计算无向连通分量，生成确定性原子工单。"""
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
            cur_touches = set(leaf_records[cur]["touches"])
            for j in range(n):
                if not visited[j] and (cur_touches & set(leaf_records[j]["touches"])):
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


_OP_META = {
    "add": ("op-add", "+ ADD", "#16a34a", "#f0fdf4", "none"),
    "modify": ("op-modify", "~ MOD", "#d97706", "#fffbeb", "none"),
    "remove": ("op-remove", "- DEL", "#dc2626", "#fef2f2", "6,4"),
    "keep": ("op-keep", "KEEP", "#475569", "#ffffff", "none"),
}


def _op_badge_html(op: str) -> str:
    cls, label, _, _, _ = _OP_META.get(op, ("op-keep", str(op), "#475569", "#ffffff", "none"))
    return f'<span class="op-badge {cls}">{_esc(label)}</span>'


def _render_architecture_svg(plan: dict) -> str:
    arch = plan.get("architecture") or {}
    modules = arch.get("modules", [])
    edges = arch.get("edges", [])
    forbidden_edges = arch.get("forbidden_edges", [])
    ownership = arch.get("state_ownership", [])
    if not modules:
        return '<svg width="480" height="80" viewBox="0 0 480 80"><text x="20" y="45" fill="#64748b">未声明架构模块</text></svg>'

    states_by_mod = {}
    for st in ownership:
        if isinstance(st, dict):
            states_by_mod.setdefault(st.get("owner_module", ""), []).append(st)

    cols = min(3, max(1, len(modules)))
    box_w, box_h, gap_x, gap_y = 280, 126, 95, 95
    coords = {}
    rects = []
    for idx, mod in enumerate(modules):
        col = idx % cols
        row = idx // cols
        x = 36 + col * (box_w + gap_x)
        y = 36 + row * (box_h + gap_y)
        coords[mod["id"]] = (x + box_w // 2, y + box_h // 2, x, y)
        mid = _esc(mod["id"])
        mop = mod.get("op", "keep")
        op_cls, op_lbl, stroke_col, fill_col, dash = _OP_META.get(mop, _OP_META["keep"])
        mprefix = _esc(mod.get("path_prefix", ""))
        ports = mod.get("ports") or []
        port_txt = ", ".join(
            f"{p.get('name', '')}{'*' if p.get('breaking') else ''}" for p in ports[:2]
        ) or "-"
        if len(ports) > 2:
            port_txt += f" (+{len(ports) - 2})"
        mod_states = states_by_mod.get(mod["id"], [])
        st_txt = ", ".join(
            f"{'Authority' if s.get('kind') == 'authority' else 'Projection'}:{s.get('id', '')}"
            for s in mod_states[:2]
        ) or "无绑定状态"

        rects.append(
            f'<g class="arch-node {op_cls}" data-module="{mid}" onclick="highlightModule(\'{mid}\')" style="cursor:pointer">'
            f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="10" fill="{fill_col}" stroke="{stroke_col}" stroke-width="2.2" stroke-dasharray="{dash}"/>'
            f'<text x="{x + 12}" y="{y + 23}" font-size="14" font-weight="700" fill="#0f172a">{mid}</text>'
            f'<rect x="{x + box_w - 66}" y="{y + 8}" width="54" height="19" rx="4" fill="{stroke_col}"/>'
            f'<text x="{x + box_w - 39}" y="{y + 21}" text-anchor="middle" font-size="10" font-weight="700" fill="#ffffff">{_esc(op_lbl)}</text>'
            f'<text x="{x + 12}" y="{y + 43}" font-size="11" font-family="monospace" fill="#475569">{mprefix}</text>'
            f'<text x="{x + 12}" y="{y + 64}" font-size="11" fill="#1e293b">Ports: {_esc(port_txt[:34])}</text>'
            f'<text x="{x + 12}" y="{y + 85}" font-size="11" fill="#0f766e">{_esc(st_txt[:36])}</text>'
            f'<text x="{x + 12}" y="{y + 106}" font-size="10" fill="#64748b">{_esc(mod.get("role", "")[:34])}</text>'
            f"</g>"
        )

    rows_total = (len(modules) + cols - 1) // cols
    svg_w = 72 + cols * box_w + max(0, cols - 1) * gap_x
    svg_h = 72 + rows_total * box_h + max(0, rows_total - 1) * gap_y + 24

    edge_elems = []
    for e_idx, edge in enumerate(edges):
        src, dst = coords.get(edge["from"]), coords.get(edge["to"])
        if not src or not dst:
            continue
        eop = edge.get("op", "keep")
        op_cls, op_lbl, stroke_col, _, dash = _OP_META.get(eop, _OP_META["keep"])
        marker = f"arrow-{eop if eop in _OP_META else 'keep'}"
        offset_y = (e_idx % 3 - 1) * 8
        mx, my = (src[0] + dst[0]) // 2, (src[1] + dst[1]) // 2 + offset_y - 6
        reason = _esc(edge.get("reason", ""))
        edge_elems.append(
            f'<g class="arch-edge {op_cls}" data-from="{_esc(edge["from"])}" data-to="{_esc(edge["to"])}">'
            f'<title>{_esc(op_lbl)}: {_esc(edge["from"])} -&gt; {_esc(edge["to"])} [{_esc(edge.get("contract", ""))}] {reason}</title>'
            f'<line x1="{src[0]}" y1="{src[1] + offset_y}" x2="{dst[0]}" y2="{dst[1] + offset_y}" '
            f'stroke="{stroke_col}" stroke-width="2.4" stroke-dasharray="{dash}" marker-end="url(#{marker})"/>'
            f'<rect x="{mx - 22}" y="{my - 9}" width="44" height="16" rx="3" fill="#ffffff" stroke="{stroke_col}" stroke-width="1"/>'
            f'<text x="{mx}" y="{my + 3}" text-anchor="middle" font-size="9" font-weight="700" fill="{stroke_col}">{_esc(op_lbl)}</text>'
            f"</g>"
        )

    for edge in forbidden_edges:
        src, dst = coords.get(edge["from"]), coords.get(edge["to"])
        if not src or not dst:
            continue
        mx, my = (src[0] + dst[0]) // 2, (src[1] + dst[1]) // 2 - 14
        reason = _esc(edge.get("reason", "禁止依赖"))
        edge_elems.append(
            f'<g class="forbid-edge" data-from="{_esc(edge["from"])}" data-to="{_esc(edge["to"])}">'
            f'<title>FORBIDDEN: {_esc(edge["from"])} -X-&gt; {_esc(edge["to"])} ({reason})</title>'
            f'<line x1="{src[0]}" y1="{src[1] - 10}" x2="{dst[0]}" y2="{dst[1] - 10}" stroke="#dc2626" stroke-width="2.2" stroke-dasharray="6,5" marker-end="url(#arrow-forbid)"/>'
            f'<circle cx="{mx}" cy="{my}" r="10" fill="#fee2e2" stroke="#dc2626" stroke-width="1.5"/>'
            f'<text x="{mx}" y="{my + 4}" text-anchor="middle" font-size="11" font-weight="700" fill="#b91c1c">✕</text>'
            f"</g>"
        )

    defs = (
        "<defs>"
        '<marker id="arrow-add" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#16a34a"/></marker>'
        '<marker id="arrow-modify" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#d97706"/></marker>'
        '<marker id="arrow-remove" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#dc2626"/></marker>'
        '<marker id="arrow-keep" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#475569"/></marker>'
        '<marker id="arrow-forbid" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#dc2626"/></marker>'
        "</defs>"
    )
    return (
        f'<svg id="arch-svg" width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}" role="img" aria-label="Architecture and State Ownership Diff Graph">'
        + defs
        + "".join(edge_elems)
        + "".join(rects)
        + "</svg>"
    )


def render_html(change_dir, output_path=None) -> tuple:
    """渲染自包含离线交互式 C4 渐进披露 LOGICAL_PLAN.html，返回 (rc, lines, html_text)。"""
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
    checkpoints = plan_ir.derive_review_checkpoints(plan)

    banner_colors = {
        "UNSIGNED": ("#fef3c7", "#d97706", "待人类逐项勾选审阅焦点并签字锁定（UNSIGNED）"),
        "SIGNED": ("#dcfce7", "#15803d", "签字快照锁有效（双凭证 --sha256 与 --ack 已验证匹配）"),
        "DRIFTED": ("#fee2e2", "#b91c1c", "告警：签字后契约/架构/核心逻辑发生漂移或缺少 --ack 确认（DRIFTED）"),
    }
    bg_col, fg_col, status_desc = banner_colors[status]
    masked_ack = f"<勾选全部 {len(checkpoints)} 项审阅焦点后解锁>"
    masked_sign_cmd = f"bash scripts/validate.sh osmp sign openspec/changes/{plan['change']} --sha256 {sha} --ack {masked_ack}"

    quotes_html = "".join(
        f'<li><span class="badge">{_esc(q["id"])}</span> {_esc(q["quote"])}</li>'
        for q in plan["symptom"]["user_quotes"]
    )
    ma = plan["symptom"]["must_answer_no"]
    red_rel = plan["symptom"]["anchor_test"]["red_log"]
    red_exists = (cdir / red_rel).is_file()

    adr_cards = []
    for adr in plan.get("adrs", []):
        risk_badge = '<span class="risk-high">HIGH RISK</span>' if adr.get("high_risk") else '<span class="badge">ADR</span>'
        rejs = "".join(
            f"<li><strong>否决方案：</strong>{_esc(alt['option'])}<br><small>否决理由：{_esc(alt['reason'])}</small></li>"
            for alt in adr.get("rejected_alternatives", [])
        )
        adr_cards.append(
            f"<div class='adr-card'>"
            f"<div class='adr-head'>{risk_badge} <strong>{_esc(adr['id'])}: {_esc(adr['title'])}</strong></div>"
            f"<p><strong>决策：</strong>{_esc(adr['decision'])}</p>"
            f"<ul>{rejs}</ul>"
            f"<p><small><strong>权衡：</strong>{_esc(adr['tradeoff'])} | 承载叶：<code>{_esc(', '.join(adr.get('leaves', [])))}</code></small></p>"
            f"</div>"
        )

    cp_items = []
    for idx, cp in enumerate(checkpoints):
        cp_items.append(
            f"<label class='review-item' data-category='{_esc(cp.get('category', ''))}'>"
            f"<input type='checkbox' class='review-check' data-cp-id='{_esc(cp.get('id', str(idx)))}' onchange='updateAckGate()'>"
            f"<span class='review-body'><strong>{_esc(cp.get('title', ''))}</strong><br>"
            f"<small>{_esc(cp.get('detail', ''))} | 叶：<code>{_esc(', '.join(cp.get('leaves', [])) or '-')}</code></small></span>"
            f"</label>"
        )

    contracts_rows = "".join(
        f"<tr>"
        f"<td><strong>{_esc(c['id'])}</strong></td>"
        f"<td><span class='badge'>{_esc(c['kind'])}</span></td>"
        f"<td><code>{_esc(c.get('witness', 'test'))}</code></td>"
        f"<td>{_esc(c.get('title', ''))}<br><small>当 {_esc(c.get('when', ''))} → 则 {_esc(c.get('then', ''))}</small></td>"
        f"<td><code>{_esc(c.get('leaf', '-'))}</code></td>"
        f"</tr>"
        for c in plan["contracts"]
    )

    arch = plan["architecture"]
    port_rows = []
    for mod in arch.get("modules", []):
        for port in mod.get("ports", []):
            brk_tag = '<span class="risk-high">BREAKING</span>' if port.get("breaking") else '<span class="badge">compat</span>'
            port_rows.append(
                f"<tr>"
                f"<td><code>{_esc(mod['id'])}</code> {_op_badge_html(mod.get('op', 'keep'))}<br><small><code>{_esc(mod.get('path_prefix', ''))}</code></small></td>"
                f"<td><code>{_esc(port['name'])}</code> {_op_badge_html(port.get('op', 'keep'))} {brk_tag}</td>"
                f"<td><code>{_esc(port['signature'])}</code></td>"
                f"<td><code>{_esc(', '.join(port.get('symbols', [])))}</code></td>"
                f"<td><code>{_esc(', '.join(port.get('leaves', [])) or '-')}</code></td>"
                f"</tr>"
            )

    edge_rows = []
    for edge in arch.get("edges", []):
        edge_rows.append(
            f"<tr>"
            f"<td><code>{_esc(edge['from'])} -&gt; {_esc(edge['to'])}</code></td>"
            f"<td>{_op_badge_html(edge.get('op', 'keep'))}</td>"
            f"<td><code>{_esc(edge.get('contract', ''))}</code></td>"
            f"<td>{_esc(edge.get('reason', ''))}</td>"
            f"<td><code>{_esc(', '.join(edge.get('leaves', [])) or '-')}</code></td>"
            f"</tr>"
        )

    ownership_rows = []
    for st in arch.get("state_ownership", []):
        kind_cls = "kind-authority" if st.get("kind") == "authority" else "kind-projection"
        ownership_rows.append(
            f"<tr>"
            f"<td><strong>{_esc(st['id'])}</strong></td>"
            f"<td><span class='kind-pill {kind_cls}'>{_esc(st['kind'])}</span> {_op_badge_html(st.get('op', 'keep'))}</td>"
            f"<td><code>{_esc(st['carrier'])}</code></td>"
            f"<td><code>{_esc(st['owner_module'])}</code></td>"
            f"<td><small>derived_from: <code>{_esc(st['derived_from'])}</code><br>"
            f"invalidated_by: {_esc(st['invalidated_by'])}<br>"
            f"rebuilt_by: {_esc(st['rebuilt_by'])}</small></td>"
            f"<td><code>{_esc(', '.join(st.get('leaves', [])) or '-')}</code></td>"
            f"</tr>"
        )

    forbid_list = "".join(
        f"<li style='color:#b91c1c'><strong>禁止</strong> <code>{_esc(e['from'])} -X-&gt; {_esc(e['to'])}</code>：{_esc(e.get('reason', ''))}</li>"
        for e in arch.get("forbidden_edges", [])
    ) or "<li>无显式禁止边</li>"

    core_logic = plan["core_logic"]
    seq_cards = []
    for seq in core_logic.get("sequences", []):
        fork = seq["fork"]
        prefix_li = "".join(
            f"<li><code>{_esc(s['from'])} -&gt; {_esc(s['to'])}</code>：{_esc(s['action'])}</li>"
            for s in seq.get("shared_prefix", [])
        ) or "<li>无共享前置</li>"
        suffix_li = "".join(
            f"<li><code>{_esc(s['from'])} -&gt; {_esc(s['to'])}</code>：{_esc(s['action'])}</li>"
            for s in seq.get("shared_suffix", [])
        ) or "<li>无共享收尾</li>"
        before_li = "".join(
            f"<li class='flow-before'><code>{_esc(s['from'])} -&gt; {_esc(s['to'])}</code>：{_esc(s['action'])}"
            + (f"<br><small>{_esc(s['note'])}</small>" if s.get("note") else "")
            + "</li>"
            for s in fork.get("branch_before", [])
        )
        after_li = "".join(
            f"<li class='flow-after'><code>{_esc(s['from'])} -&gt; {_esc(s['to'])}</code>：{_esc(s['action'])}"
            + (f"<br><small>{_esc(s['note'])}</small>" if s.get("note") else "")
            + "</li>"
            for s in fork.get("branch_after", [])
        )
        seq_cards.append(
            f"<div class='logic-card'>"
            f"<h4>{_esc(seq['id'])}：{_esc(seq['title'])} <span class='badge'>{_esc(fork['equivalence'])}</span></h4>"
            f"<p><small>参与者：{_esc(', '.join(seq.get('participants', [])))} | 承载叶：<code>{_esc(', '.join(seq.get('leaves', [])))}</code></small></p>"
            f"<div class='shared-box'><strong>Shared Prefix（共享前置）</strong><ul>{prefix_li}</ul></div>"
            f"<div class='div-point'><strong>分叉点（Divergence Point）：</strong>{_esc(fork['divergence_point'])}</div>"
            f"<div class='flow-grid'>"
            f"<div><h5>Before（变更前：{ _esc(fork['guard_before']) }）</h5><ul style='padding-left:0'>{before_li}</ul></div>"
            f"<div><h5>After（变更后：{ _esc(fork['guard_after']) }）</h5><ul style='padding-left:0'>{after_li}</ul></div>"
            f"</div>"
            f"<div class='shared-box'><strong>Shared Suffix（共享收尾）</strong><ul>{suffix_li}</ul></div>"
            f"</div>"
        )

    sm_cards = []
    for sm in core_logic.get("state_machines", []):
        inv_li = "".join(f"<li>{_esc(inv)}</li>" for inv in sm.get("invariants", []))
        tr_rows = []
        for tr in sm.get("transitions", []):
            fp = tr["failure_post"]
            tr_rows.append(
                f"<tr>"
                f"<td><code>{_esc(tr['id'])}</code> {_op_badge_html(tr.get('op', 'keep'))}</td>"
                f"<td><code>{_esc(tr['from_state'])} -&gt; {_esc(tr['to_state'])}</code></td>"
                f"<td><strong>Event:</strong> <code>{_esc(tr['event'])}</code><br>"
                f"<strong>Guard:</strong> {_esc(tr['guard'])}<br>"
                f"<strong>Action:</strong> {_esc(tr['action'])}</td>"
                f"<td class='fp-cell'><div class='fp-disk'><strong>disk:</strong> {_esc(fp['disk'])}</div>"
                f"<div class='fp-mem'><strong>memory:</strong> {_esc(fp['memory'])}</div>"
                f"<div class='fp-retry'><strong>retry:</strong> {_esc(fp['retry'])}</div></td>"
                f"<td><code>{_esc(', '.join(tr.get('leaves', [])) or '-')}</code></td>"
                f"</tr>"
            )
        sm_cards.append(
            f"<div class='logic-card'>"
            f"<h4>{_esc(sm['id'])}：{_esc(sm['title'])}</h4>"
            f"<p><small>States：<code>{_esc(', '.join(sm.get('states', [])))}</code></small></p>"
            f"<div><strong>Invariants（系统不变量）：</strong><ul>{inv_li}</ul></div>"
            f"<table><thead><tr><th>转移</th><th>迁移</th><th>事件 / 守卫 / 动作</th><th>异常后置三态（failure_post）</th><th>承载叶</th></tr></thead>"
            f"<tbody>{''.join(tr_rows)}</tbody></table>"
            f"</div>"
        )

    by_wave = {}
    for wo in orders:
        by_wave.setdefault(wo["wave"], []).append(wo)

    dag_columns = []
    for w in sorted(by_wave):
        cards = []
        for wo in by_wave[w]:
            wid = _esc(wo["wo_id"])
            merge_badge = (
                f"<span class='merge-tag'>自动合单 ({len(wo['leaves'])} 叶共享 {_esc(', '.join(wo['shared_touches']))})</span>"
                if wo["merged"]
                else "<span class='parallel-tag'>独立原子单</span>"
            )
            leaves_chips = "".join(f"<code>{_esc(fid)}</code> " for fid in wo["leaves"])
            cards.append(
                f"<div class='wo-card status-{_esc(wo['status'])}' data-wo='{wid}' onclick=\"openDrawer('{wid}')\">"
                f"<div class='wo-head'><strong>{wid}</strong> <span class='st-pill'>{_esc(wo['status'].upper())}</span></div>"
                f"<div>{merge_badge}</div>"
                f"<div class='wo-leaves'>{leaves_chips}</div>"
                f"<div class='wo-touches'>写面 ({len(wo['touches'])}): {_esc(', '.join(wo['touches'][:3]))}</div>"
                f"</div>"
            )
        dag_columns.append(
            f"<div class='wave-col'><h4>Wave {w}（并发宽度 {len(by_wave[w])}）</h4>" + "".join(cards) + "</div>"
        )

    safe_json = json.dumps(
        {
            "change": plan["change"],
            "sha": sha,
            "ack": ack,
            "total_checkpoints": len(checkpoints),
            "orders": {wo["wo_id"]: wo for wo in orders},
            "modules": arch.get("modules", []),
            "edges": arch.get("edges", []),
            "forbidden_edges": arch.get("forbidden_edges", []),
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    arch_svg = _render_architecture_svg(plan)
    strict_label = "开启 (strict_edges=true)" if arch.get("strict_edges") else "关闭 (strict_edges=false)"

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>逻辑执行计划 - {_esc(plan['change'])}</title>
<style>
  :root {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; background: #f8fafc; }}
  body {{ margin: 0; padding: 0; }}
  .banner {{ padding: 16px 24px; background: {bg_col}; border-bottom: 2px solid {fg_col}; display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; }}
  .banner-status {{ font-weight: 800; color: {fg_col}; font-size: 15px; }}
  .cmd-box {{ font-family: monospace; font-size: 12px; background: rgba(255,255,255,0.9); padding: 8px 12px; border-radius: 6px; border: 1px solid #cbd5e1; max-width: 720px; word-break: break-all; }}
  header {{ padding: 18px 24px 8px; background: #ffffff; border-bottom: 1px solid #e2e8f0; }}
  .tabs {{ display: flex; gap: 8px; margin-top: 12px; flex-wrap: wrap; }}
  .tab-btn {{ padding: 8px 14px; border: 1px solid #cbd5e1; background: #f1f5f9; border-radius: 6px 6px 0 0; cursor: pointer; font-weight: 600; }}
  .tab-btn.active {{ background: #0f172a; color: #ffffff; border-color: #0f172a; }}
  main {{ padding: 20px 24px; max-width: 1320px; }}
  .view-panel {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 20px; margin-bottom: 20px; }}
  .hidden {{ display: none; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 12px; }}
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
  .adr-card {{ border: 1px solid #cbd5e1; border-left: 4px solid #0f172a; border-radius: 8px; padding: 12px 16px; margin-bottom: 12px; background: #f8fafc; }}
  .adr-head {{ font-size: 14px; margin-bottom: 6px; }}
  .review-box {{ border: 2px solid #0f172a; border-radius: 8px; padding: 14px 16px; margin-top: 14px; background: #f8fafc; }}
  .review-item {{ display: flex; gap: 10px; align-items: flex-start; padding: 8px 10px; border: 1px solid #e2e8f0; border-radius: 6px; background: #ffffff; margin-bottom: 8px; cursor: pointer; }}
  .review-check {{ margin-top: 4px; transform: scale(1.15); cursor: pointer; }}
  .sign-gate {{ margin-top: 12px; padding: 12px; border-radius: 6px; background: #0f172a; color: #f8fafc; }}
  .sign-gate code {{ display: block; font-size: 12px; word-break: break-all; margin-bottom: 8px; color: #fde68a; }}
  .sign-gate button {{ padding: 6px 12px; border-radius: 5px; border: none; font-weight: 700; cursor: pointer; background: #22c55e; color: #052e16; }}
  .sign-gate button:disabled {{ background: #475569; color: #cbd5e1; cursor: not-allowed; }}
  .logic-card {{ border: 1px solid #cbd5e1; border-radius: 8px; padding: 14px; margin-bottom: 16px; background: #ffffff; }}
  .shared-box {{ background: #f8fafc; border: 1px dashed #94a3b8; border-radius: 6px; padding: 8px 12px; margin: 8px 0; }}
  .div-point {{ background: #fef3c7; border-left: 4px solid #d97706; padding: 8px 12px; border-radius: 4px; margin: 8px 0; }}
  .flow-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
  .flow-before {{ background: #fef2f2; border-left: 4px solid #ef4444; padding: 8px 12px; margin-bottom: 8px; list-style: none; border-radius: 4px; }}
  .flow-after {{ background: #f0fdf4; border-left: 4px solid #22c55e; padding: 8px 12px; margin-bottom: 8px; list-style: none; border-radius: 4px; }}
  .fp-cell div {{ padding: 3px 6px; border-radius: 4px; margin-bottom: 4px; font-size: 12px; }}
  .fp-disk {{ background: #fef2f2; border-left: 3px solid #dc2626; }}
  .fp-mem {{ background: #eff6ff; border-left: 3px solid #2563eb; }}
  .fp-retry {{ background: #f0fdf4; border-left: 3px solid #16a34a; }}
  .dag-grid {{ display: flex; gap: 20px; overflow-x: auto; padding-bottom: 10px; }}
  .wave-col {{ min-width: 290px; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px; }}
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
    <div class="banner-status">Banner: {status} — {status_desc}</div>
    <div style="font-size:12px;margin-top:4px">semantic_sha256: <code>{sha}</code></div>
  </div>
  <div class="cmd-box" id="banner-sign-cmd">{_esc(masked_sign_cmd)}</div>
</div>
<header>
  <h2 style="margin:0">逻辑执行计划：{_esc(plan['change'])}</h2>
  <p style="margin:6px 0 0;color:#475569;font-size:14px">{_esc(plan['why'])}（已证叶 {len(proven)} / {sum(len(d['leaves']) for d in plan['domains'])}）</p>
  <div class="tabs">
    <button class="tab-btn active" onclick="switchView('all', this)">全览模式</button>
    <button class="tab-btn" onclick="switchView('view-review', this)">1. ADR 与主动审阅台</button>
    <button class="tab-btn" onclick="switchView('view-architecture', this)">2. 架构与状态主权 Diff</button>
    <button class="tab-btn" onclick="switchView('view-logic', this)">3. 核心逻辑分叉与转移三态</button>
    <button class="tab-btn" onclick="switchView('view-dag', this)">4. 实施工单 DAG</button>
  </div>
</header>
<main>
  <section id="view-review" class="view-panel">
    <h3>视图 1：Why、高风险 ADR 决策对比与 Parnas 主动审阅勾选台</h3>
    <ul>{quotes_html}</ul>
    <p><strong>首日直译红锚</strong>：<code>{_esc(plan['symptom']['anchor_test']['command'])}</code>
       （红日志 <code>{_esc(red_rel)}</code>：{"已在档" if red_exists else "待采证"}）</p>
    <p><strong>必答一问</strong>：{_esc(ma['question'])}<br><strong>回答</strong>：{_esc(ma['answer'])}</p>
    <h4>架构决策对比卡（ADR）</h4>
    {''.join(adr_cards)}
    <div class="review-box" id="review-checklist">
      <h4>Parnas 主动设计审阅勾选台（已确认 <span id="checked-count">0</span> / <span id="total-count">{len(checkpoints)}</span> 项）</h4>
      {''.join(cp_items)}
      <div class="sign-gate">
        <code id="ack-sign-cmd">{_esc(masked_sign_cmd)}</code>
        <button id="copy-sign-btn" disabled onclick="copySignCmd()">勾选全部 {len(checkpoints)} 项审阅焦点后解锁签字命令</button>
      </div>
    </div>
    <h4>契约清单</h4>
    <table>
      <thead><tr><th>ID</th><th>类型</th><th>见证</th><th>契约条件与承诺</th><th>承载叶</th></tr></thead>
      <tbody>{contracts_rows}</tbody>
    </table>
  </section>

  <section id="view-architecture" class="view-panel">
    <h3>视图 2：同构叠加染色架构与状态主权 Diff（点击模块高亮 1 跳爆炸半径）</h3>
    <p><small>边界闭合模式：<strong>{_esc(strict_label)}</strong> | 图例：{_op_badge_html('add')} {_op_badge_html('modify')} {_op_badge_html('remove')} {_op_badge_html('keep')} <button onclick="resetHighlight()" style="margin-left:8px;cursor:pointer">重置高亮</button></small></p>
    <div style="overflow-x:auto">{arch_svg}</div>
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
  </section>

  <section id="view-logic" class="view-panel">
    <h3>视图 3：双核心逻辑增量视图（对齐时序控制流分叉 + 状态机异常后置三态）</h3>
    {''.join(seq_cards)}
    {''.join(sm_cards)}
  </section>

  <section id="view-dag" class="view-panel">
    <h3>视图 4：按拓扑波次与触碰集自动合单的实施工单 DAG（点击工单下钻叶与三锚明细）</h3>
    <div class="dag-grid">{''.join(dag_columns)}</div>
  </section>
</main>

<aside id="wo-drawer" class="closed">
  <button onclick="closeDrawer()" style="float:right;cursor:pointer">关闭 ✕</button>
  <h3 id="drawer-title">工单明细</h3>
  <div id="drawer-body"></div>
</aside>

<script>
const PLAN_DATA = {safe_json};
let activeModule = null;
function switchView(target, btn) {{
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  document.querySelectorAll('.view-panel').forEach(sec => {{
    if (target === 'all' || sec.id === target) sec.classList.remove('hidden');
    else sec.classList.add('hidden');
  }});
}}
function escHtml(s) {{
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}
function updateAckGate() {{
  const boxes = Array.from(document.querySelectorAll('.review-check'));
  const checked = boxes.filter(b => b.checked).length;
  document.getElementById('checked-count').textContent = String(checked);
  const cmdEl = document.getElementById('ack-sign-cmd');
  const bannerEl = document.getElementById('banner-sign-cmd');
  const btn = document.getElementById('copy-sign-btn');
  if (checked === boxes.length && boxes.length > 0) {{
    const fullCmd = 'bash scripts/validate.sh osmp sign openspec/changes/' + PLAN_DATA.change + ' --sha256 ' + PLAN_DATA.sha + ' --ack ' + PLAN_DATA.ack;
    cmdEl.textContent = fullCmd;
    bannerEl.textContent = fullCmd;
    btn.disabled = false;
    btn.textContent = '复制完整 --ack 签字命令';
  }} else {{
    const remain = boxes.length - checked;
    const masked = 'bash scripts/validate.sh osmp sign openspec/changes/' + PLAN_DATA.change + ' --sha256 ' + PLAN_DATA.sha + ' --ack <尚余 ' + remain + ' 项待勾选解锁>';
    cmdEl.textContent = masked;
    bannerEl.textContent = masked;
    btn.disabled = true;
    btn.textContent = '勾选全部 ' + boxes.length + ' 项审阅焦点后解锁签字命令';
  }}
}}
function copySignCmd() {{
  const text = document.getElementById('ack-sign-cmd').textContent;
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text);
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
  document.querySelectorAll('.wo-card').forEach(card => {{ card.style.outline = 'none'; }});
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
  document.querySelectorAll('.wo-card').forEach(card => {{
    const wo = PLAN_DATA.orders[card.dataset.wo];
    const hit = wo && wo.touches.some(t => t.startsWith(mod.path_prefix) || mod.path_prefix.startsWith(t));
    card.style.outline = hit ? '3px solid #2563eb' : 'none';
  }});
}}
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
