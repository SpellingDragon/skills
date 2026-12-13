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
    lock_file = cdir / ".osmp" / "plan.lock.json"
    if not lock_file.is_file():
        return {
            "status": "UNSIGNED",
            "current_sha256": current_sha,
            "locked_sha256": "",
            "signed_at": "",
        }
    try:
        lock = json.loads(lock_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {
            "status": "DRIFTED",
            "current_sha256": current_sha,
            "locked_sha256": "corrupted",
            "signed_at": "",
        }
    locked_sha = str(lock.get("semantic_sha256", ""))
    status = "SIGNED" if locked_sha == current_sha else "DRIFTED"
    return {
        "status": status,
        "current_sha256": current_sha,
        "locked_sha256": locked_sha,
        "signed_at": str(lock.get("signed_at", "")),
    }


def _render_architecture_svg(plan: dict) -> str:
    modules = plan["architecture"].get("modules", [])
    allow_edges = plan["architecture"].get("allow_edges", [])
    forbidden_edges = plan["architecture"].get("forbidden_edges", [])
    if not modules:
        return '<svg width="480" height="80" viewBox="0 0 480 80"><text x="20" y="45" fill="#64748b">未声明架构模块</text></svg>'

    cols = min(3, max(1, len(modules)))
    box_w, box_h, gap_x, gap_y = 220, 74, 90, 90
    coords = {}
    rects = []
    for idx, mod in enumerate(modules):
        col = idx % cols
        row = idx // cols
        x = 40 + col * (box_w + gap_x)
        y = 40 + row * (box_h + gap_y)
        coords[mod["id"]] = (x + box_w // 2, y + box_h // 2, x, y)
        mid = _esc(mod["id"])
        mprefix = _esc(mod.get("path_prefix", ""))
        mrole = _esc(mod.get("role", ""))
        rects.append(
            f'<g class="arch-node" data-module="{mid}" onclick="highlightModule(\'{mid}\')" style="cursor:pointer">'
            f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="10" fill="#ffffff" stroke="#334155" stroke-width="2"/>'
            f'<text x="{x + 14}" y="{y + 24}" font-size="14" font-weight="700" fill="#0f172a">{mid}</text>'
            f'<text x="{x + 14}" y="{y + 44}" font-size="11" font-family="monospace" fill="#475569">{mprefix}</text>'
            f'<text x="{x + 14}" y="{y + 62}" font-size="11" fill="#64748b">{mrole[:24]}</text>'
            f"</g>"
        )

    rows_total = (len(modules) + cols - 1) // cols
    svg_w = 80 + cols * box_w + max(0, cols - 1) * gap_x
    svg_h = 80 + rows_total * box_h + max(0, rows_total - 1) * gap_y + 30

    edge_elems = []
    for edge in allow_edges:
        src, dst = coords.get(edge["from"]), coords.get(edge["to"])
        if not src or not dst:
            continue
        reason = _esc(edge.get("reason", "允许依赖"))
        edge_elems.append(
            f'<g class="allow-edge"><title>ALLOW: {_esc(edge["from"])} -&gt; {_esc(edge["to"])} ({reason})</title>'
            f'<line x1="{src[0]}" y1="{src[1]}" x2="{dst[0]}" y2="{dst[1]}" stroke="#16a34a" stroke-width="2.5" marker-end="url(#arrow-allow)"/>'
            f"</g>"
        )

    for edge in forbidden_edges:
        src, dst = coords.get(edge["from"]), coords.get(edge["to"])
        if not src or not dst:
            continue
        mx, my = (src[0] + dst[0]) // 2, (src[1] + dst[1]) // 2 - 8
        reason = _esc(edge.get("reason", "禁止依赖"))
        edge_elems.append(
            f'<g class="forbid-edge"><title>FORBIDDEN: {_esc(edge["from"])} -X-&gt; {_esc(edge["to"])} ({reason})</title>'
            f'<line x1="{src[0]}" y1="{src[1] - 6}" x2="{dst[0]}" y2="{dst[1] - 6}" stroke="#dc2626" stroke-width="2.5" stroke-dasharray="6,5" marker-end="url(#arrow-forbid)"/>'
            f'<circle cx="{mx}" cy="{my}" r="10" fill="#fee2e2" stroke="#dc2626" stroke-width="1.5"/>'
            f'<text x="{mx - 4}" y="{my + 4}" font-size="11" font-weight="700" fill="#b91c1c">✕</text>'
            f"</g>"
        )

    defs = (
        "<defs>"
        '<marker id="arrow-allow" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto">'
        '<path d="M0,0 L0,6 L9,3 z" fill="#16a34a"/></marker>'
        '<marker id="arrow-forbid" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto">'
        '<path d="M0,0 L0,6 L9,3 z" fill="#dc2626"/></marker>'
        "</defs>"
    )
    return (
        f'<svg width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}" role="img" aria-label="Architecture Graph">'
        + defs
        + "".join(edge_elems)
        + "".join(rects)
        + "</svg>"
    )


def render_html(change_dir, output_path=None) -> tuple:
    """渲染自包含离线交互式 LOGICAL_PLAN.html，返回 (rc, lines, html_text)。"""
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

    banner_colors = {
        "UNSIGNED": ("#fef3c7", "#d97706", "待人类审阅签字锁定（未签字前喂食器拒绝派发执行工单）"),
        "SIGNED": ("#dcfce7", "#15803d", "签字快照锁有效（契约、禁边与症状锚受语义哈希保护）"),
        "DRIFTED": ("#fee2e2", "#b91c1c", "告警：签字后契约或禁边发生漂移，喂食器已自动打回检查点"),
    }
    bg_col, fg_col, status_desc = banner_colors[status]
    sign_cmd = f"bash scripts/validate.sh osmp sign openspec/changes/{plan['change']} --sha256 {sha}"

    quotes_html = "".join(
        f'<li><span class="badge">{_esc(q["id"])}</span> {_esc(q["quote"])}</li>'
        for q in plan["symptom"]["user_quotes"]
    )
    ma = plan["symptom"]["must_answer_no"]
    red_rel = plan["symptom"]["anchor_test"]["red_log"]
    red_exists = (cdir / red_rel).is_file()

    contracts_rows = "".join(
        f"<tr>"
        f"<td><strong>{_esc(c['id'])}</strong></td>"
        f"<td><span class='badge'>{_esc(c['kind'])}</span></td>"
        f"<td><code>{_esc(c.get('witness', 'test'))}</code></td>"
        f"<td>{_esc(c.get('title', ''))}<br><small>当 {_esc(c.get('when', ''))} → 则 {_esc(c.get('then', ''))}</small></td>"
        f"<td><code>{_esc(c.get('leaf', '-'))}</code></td>"
        f"<td><code>{_esc(c.get('mutation', '-'))}</code></td>"
        f"</tr>"
        for c in plan["contracts"]
    )

    before_steps = "".join(f"<li class='flow-before'>{_esc(s)}</li>" for s in plan["dataflow"].get("before", []))
    after_steps = "".join(f"<li class='flow-after'>{_esc(s)}</li>" for s in plan["dataflow"].get("after", []))

    forbid_list = "".join(
        f"<li style='color:#b91c1c'><strong>禁止</strong> <code>{_esc(e['from'])} -&gt; {_esc(e['to'])}</code>：{_esc(e.get('reason', ''))}</li>"
        for e in plan["architecture"].get("forbidden_edges", [])
    ) or "<li>无显式禁止边</li>"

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
        {"orders": {wo["wo_id"]: wo for wo in orders}, "modules": plan["architecture"].get("modules", [])},
        ensure_ascii=False,
    ).replace("</", "<\\/")

    arch_svg = _render_architecture_svg(plan)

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
  .cmd-box {{ font-family: monospace; font-size: 12px; background: rgba(255,255,255,0.85); padding: 6px 10px; border-radius: 6px; border: 1px solid #cbd5e1; }}
  header {{ padding: 18px 24px 8px; background: #ffffff; border-bottom: 1px solid #e2e8f0; }}
  .tabs {{ display: flex; gap: 8px; margin-top: 12px; }}
  .tab-btn {{ padding: 8px 14px; border: 1px solid #cbd5e1; background: #f1f5f9; border-radius: 6px 6px 0 0; cursor: pointer; font-weight: 600; }}
  .tab-btn.active {{ background: #0f172a; color: #ffffff; border-color: #0f172a; }}
  main {{ padding: 20px 24px; max-width: 1280px; }}
  .view-panel {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 20px; margin-bottom: 20px; }}
  .hidden {{ display: none; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 12px; }}
  th, td {{ border: 1px solid #e2e8f0; padding: 8px 10px; text-align: left; vertical-align: top; }}
  th {{ background: #f1f5f9; }}
  .badge {{ display: inline-block; padding: 2px 7px; border-radius: 4px; background: #e2e8f0; font-size: 12px; font-weight: 700; }}
  .flow-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }}
  .flow-before {{ background: #fef2f2; border-left: 4px solid #ef4444; padding: 8px 12px; margin-bottom: 8px; list-style: none; border-radius: 4px; }}
  .flow-after {{ background: #f0fdf4; border-left: 4px solid #22c55e; padding: 8px 12px; margin-bottom: 8px; list-style: none; border-radius: 4px; }}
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
  <div class="cmd-box">{_esc(sign_cmd)}</div>
</div>
<header>
  <h2 style="margin:0">逻辑执行计划：{_esc(plan['change'])}</h2>
  <p style="margin:6px 0 0;color:#475569;font-size:14px">{_esc(plan['why'])}（已证叶 {len(proven)} / {sum(len(d['leaves']) for d in plan['domains'])}）</p>
  <div class="tabs">
    <button class="tab-btn active" onclick="switchView('all', this)">全览模式</button>
    <button class="tab-btn" onclick="switchView('view-contracts', this)">1. 症状与契约 Diff</button>
    <button class="tab-btn" onclick="switchView('view-architecture', this)">2. 模块架构与禁边</button>
    <button class="tab-btn" onclick="switchView('view-dataflow', this)">3. 数据流 Before/After</button>
    <button class="tab-btn" onclick="switchView('view-dag', this)">4. 合单里程碑 DAG</button>
  </div>
</header>
<main>
  <section id="view-contracts" class="view-panel">
    <h3>视图 1：用户原话症状、必答一问与契约增量</h3>
    <ul>{quotes_html}</ul>
    <p><strong>首日直译红锚</strong>：<code>{_esc(plan['symptom']['anchor_test']['command'])}</code>
       （红日志 <code>{_esc(red_rel)}</code>：{"已在档" if red_exists else "待采证"}）</p>
    <p><strong>必答一问</strong>：{_esc(ma['question'])}<br><strong>回答</strong>：{_esc(ma['answer'])}</p>
    <table>
      <thead><tr><th>ID</th><th>类型</th><th>见证</th><th>契约条件与承诺</th><th>承载叶</th><th>变异文件</th></tr></thead>
      <tbody>{contracts_rows}</tbody>
    </table>
  </section>

  <section id="view-architecture" class="view-panel">
    <h3>视图 2：模块边界与禁止依赖边（点击模块高亮触碰工单）</h3>
    {arch_svg}
    <ul>{forbid_list}</ul>
  </section>

  <section id="view-dataflow" class="view-panel">
    <h3>视图 3：数据与状态流 Before / After 对比</h3>
    <div class="flow-grid">
      <div><h4>变更前（痛点路径）</h4><ul style="padding-left:0">{before_steps}</ul></div>
      <div><h4>变更后（单一真源路径）</h4><ul style="padding-left:0">{after_steps}</ul></div>
    </div>
  </section>

  <section id="view-dag" class="view-panel">
    <h3>视图 4：按触碰集自动合单的里程碑工单 DAG（点击工单下钻叶与三锚明细）</h3>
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
function highlightModule(modId) {{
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
