#!/usr/bin/env python3
"""Plan IR 向下物理层单向确定性编译器（⚙ plan_compile）。

架构约束：仅依赖标准库、plan_ir、leaf（只读台账）与 verdict；严禁反向导入 osmp 或 logical_view。
"""
import ast
import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import leaf  # noqa: E402
import plan_ir  # noqa: E402
from verdict import fail, ok  # noqa: E402

NON_PRODUCT_PREFIXES = {
    ".github", "benchmarks", "docs", "examples", "golden",
    "openspec", "scripts", "test", "tests",
}
CLOSURE_HEAD = "\t".join([
    "leaf_id", "entry_file", "entry_symbol", "e2e_anchor", "failure_anchor",
    "post_disk", "post_memory", "post_retry", "recovery_anchor", "derived",
])
DERIVED_HEAD = "\t".join([
    "structure", "authority", "invalidated_by", "rebuilt_by", "evidence_file",
])
CLAIMS_HEAD_12 = "\t".join([
    "id", "kind", "spec", "state", "leaf", "test",
    "command", "red_log", "mutation", "require", "forbid", "witness",
])


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _infer_repo_root(change_dir: Path, repo_root=None) -> Path:
    if repo_root:
        return Path(repo_root).resolve()
    resolved = change_dir.resolve()
    for parent in (resolved, *resolved.parents):
        if parent.name == "changes" and parent.parent.name == "openspec":
            return parent.parent.parent
    return resolved.parent


def proven_leaves(change_dir) -> set:
    """从 acceptance/ledger.tsv 读取最新凭据为 exit=0 的已证叶集合 {'<domain>#<leaf>'}。"""
    rows = leaf.read_ledger(str(change_dir))
    latest = {}
    for cells in rows:
        if len(cells) >= 6:
            latest[(cells[1].strip(), cells[2].strip())] = cells[5].strip()
    return {f"{dom}#{lid}" for (dom, lid), code in latest.items() if code == "0"}


def _compute_waves(plan: dict) -> list:
    graph = plan_ir.leaf_graph(plan)
    memo = {}

    def depth(node: str) -> int:
        if node in memo:
            return memo[node]
        prereqs = graph.get(node, set())
        val = 1 if not prereqs else 1 + max(depth(p) for p in prereqs)
        memo[node] = val
        return val

    by_wave = {}
    for dom in plan["domains"]:
        for lf in dom["leaves"]:
            fid = f"{dom['id']}#{lf['id']}"
            w = depth(fid)
            by_wave.setdefault(w, []).append(fid)
    return [(w, by_wave[w]) for w in sorted(by_wave)]


def _is_test_path(rel_path: str) -> bool:
    parts = rel_path.replace("\\", "/").split("/")
    base = parts[-1]
    return (
        "tests" in parts[:-1]
        or base.startswith("test_")
        or base.endswith(("_test.py", "_test.go", "_test.rs", ".spec.ts", ".test.ts"))
    )


def _is_product_source(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lstrip("./")
    if not norm.endswith((".py", ".go", ".rs")):
        return False
    if _is_test_path(norm):
        return False
    first = norm.split("/", 1)[0]
    return first not in NON_PRODUCT_PREFIXES


def _py_declared_symbols(file_path: Path) -> list:
    if not file_path.is_file() or file_path.suffix != ".py":
        return []
    try:
        tree = ast.parse(file_path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return []
    found = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if not node.name.startswith("test") and not node.name.startswith("Test"):
                found.append(node.name)
    return found


def _test_body_mentions(repo: Path, test_files: list, test_name: str, symbol: str) -> bool:
    for rel in test_files:
        p = repo / rel
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if test_name in text and re.search(rf"\b{re.escape(symbol)}\b", text):
            return True
    return False


def _derive_closure_row(lf: dict, repo: Path):
    explicit = lf.get("closure")
    if isinstance(explicit, dict):
        raw_derived = explicit.get("derived", "")
        return "\t".join([
            lf["id"],
            explicit["entry_file"],
            explicit["entry_symbol"],
            explicit.get("e2e_anchor", lf["anchors"]["pos"][0]),
            explicit.get("failure_anchor", lf["anchors"]["neg"][0]),
            explicit.get("post_disk", "异常路径不写半成品"),
            explicit.get("post_memory", "异常路径不留脏状态"),
            explicit.get("post_retry", "重试幂等一致"),
            explicit.get("recovery_anchor", lf["anchors"]["pos"][0]),
            "" if raw_derived in ("-", None) else str(raw_derived),
        ])

    prod_touches = [t for t in lf["touches"] if _is_product_source(t)]
    if not prod_touches:
        return None
    test_touches = [t for t in lf["touches"] if _is_test_path(t)]
    pos0 = lf["anchors"]["pos"][0]
    neg0 = lf["anchors"]["neg"][0]
    cons_file, _, cons_sym = lf["anchors"]["consumer"].partition("#")

    chosen_file, chosen_sym = cons_file, cons_sym
    if not _test_body_mentions(repo, test_touches, pos0, cons_sym):
        for pfile in prod_touches:
            for sym in _py_declared_symbols(repo / pfile):
                if _test_body_mentions(repo, test_touches, pos0, sym):
                    chosen_file, chosen_sym = pfile, sym
                    break
            if (chosen_file, chosen_sym) != (cons_file, cons_sym):
                break

    return "\t".join([
        lf["id"],
        chosen_file,
        chosen_sym,
        pos0,
        neg0,
        "异常路径不留残余落盘",
        "异常路径不留不一致内存态",
        "同输入重试幂等一致",
        pos0,
        "",
    ])


def _read_existing_ledger_notes(orch_path: Path) -> list:
    if not orch_path.is_file():
        return []
    text = orch_path.read_text(encoding="utf-8")
    if "## 四、台账" not in text:
        return []
    tail = text.split("## 四、台账", 1)[1]
    return [line for line in tail.splitlines() if line.strip().startswith("- ")]


def _render_top_proposal(plan: dict) -> str:
    quotes = "\n".join(
        f"- **{q['id']}**：「{q['quote']}」" for q in plan["symptom"]["user_quotes"]
    )
    domains = "\n".join(
        f"- **{d['id']}**（{d.get('milestone') or d['responsibility']}）：{d['responsibility']}"
        for d in plan["domains"]
    )
    ma = plan["symptom"]["must_answer_no"]
    return (
        f"# Proposal: {plan['change']}\n\n"
        f"## Why\n\n{plan['why']}\n\n"
        f"### 用户原话症状\n\n{quotes}\n\n"
        f"### 必答一问\n\n- 问：{ma['question']}\n- 答：{ma['answer']}\n\n"
        f"## What Changes\n\n{domains}\n"
    )


_OP_BADGE = {
    "add": "+ add",
    "modify": "~ modify",
    "remove": "- remove",
    "keep": "keep",
}


def _md_cell(val) -> str:
    return str(val if val is not None else "").replace("|", "\\|").replace("\n", " ").strip()


def _resolve_evidence_file(path_prefix: str, repo: Path):
    norm = path_prefix.replace("\\", "/").strip("/")
    target = repo / norm
    if target.is_file() and target.suffix in (".py", ".go", ".rs"):
        return norm, target
    if target.is_dir():
        for ext in ("*.py", "*.go", "*.rs"):
            matches = sorted(target.rglob(ext))
            if matches:
                first = matches[0]
                return str(first.relative_to(repo)).replace("\\", "/"), first
    return None, None


def _extract_source_symbols(fpath: Path) -> set:
    text = fpath.read_text(encoding="utf-8", errors="replace")
    if fpath.suffix == ".py":
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return set()
        syms = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                syms.add(node.name)
            elif isinstance(node, ast.ClassDef):
                syms.add(node.name)
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        syms.add(sub.name)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    for name in ast.walk(tgt):
                        if isinstance(name, ast.Name):
                            syms.add(name.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                syms.add(node.target.id)
        return syms
    if fpath.suffix == ".go":
        syms = set(re.findall(r"\bfunc\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\(", text))
        syms.update(re.findall(r"\btype\s+([A-Za-z_]\w*)\b", text))
        return syms
    if fpath.suffix == ".rs":
        syms = set(re.findall(r"\bfn\s+([A-Za-z_]\w*)", text))
        syms.update(re.findall(r"\b(?:struct|enum)\s+([A-Za-z_]\w*)", text))
        return syms
    return set()


def _pick_declared_symbol(raw_text: str, declared: set, port_syms: list, preferred_hints: tuple) -> str:
    for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", raw_text or ""):
        if tok in declared:
            return tok
    for sym in port_syms:
        if sym in declared:
            return sym
    non_dunder = sorted(s for s in declared if not s.startswith("__"))
    pool = non_dunder or sorted(declared)
    for hint in preferred_hints:
        for s in pool:
            if hint in s.lower():
                return s
    return pool[0] if pool else ""


def _derive_projection_rows(plan: dict, repo: Path) -> tuple:
    modules = {m["id"]: m for m in plan.get("architecture", {}).get("modules", []) if isinstance(m, dict)}
    top_rows = []
    by_domain = {}
    seen_top_auth = set()
    seen_dom_auth = {}
    explicit_structures = set()

    for dom in plan.get("domains", []):
        if not isinstance(dom, dict):
            continue
        dom_id = dom.get("id", "")
        for d_item in dom.get("derived") or []:
            if not isinstance(d_item, dict):
                continue
            struct_id = str(d_item.get("structure", "")).strip()
            base_auth = str(d_item.get("authority", "")).strip() or struct_id
            inv_sym = str(d_item.get("invalidated_by", "")).strip()
            reb_sym = str(d_item.get("rebuilt_by", "")).strip()
            ev_rel = str(d_item.get("evidence_file", "")).strip()
            if not (struct_id and inv_sym and reb_sym and ev_rel):
                continue
            explicit_structures.add(struct_id)
            top_auth = base_auth if base_auth not in seen_top_auth else f"{base_auth}#{struct_id}"
            seen_top_auth.add(top_auth)
            top_rows.append("\t".join([struct_id, top_auth, inv_sym, reb_sym, ev_rel]))
            dom_seen = seen_dom_auth.setdefault(dom_id, set())
            dom_auth = base_auth if base_auth not in dom_seen else f"{base_auth}#{struct_id}"
            dom_seen.add(dom_auth)
            by_domain.setdefault(dom_id, []).append("\t".join([struct_id, dom_auth, inv_sym, reb_sym, ev_rel]))

    for st in plan.get("architecture", {}).get("state_ownership", []):
        if not isinstance(st, dict) or st.get("kind") != "projection":
            continue
        if st.get("id") in explicit_structures:
            continue
        mod = modules.get(st.get("owner_module"))
        if not mod:
            continue
        hint_file = str(st.get("evidence_file", "")).strip()
        ev_rel, ev_abs = _resolve_evidence_file(hint_file or mod.get("path_prefix", ""), repo)
        if not ev_rel or ev_abs is None:
            continue
        declared = _extract_source_symbols(ev_abs)
        if not declared:
            continue
        port_syms = []
        for p in mod.get("ports") or []:
            port_syms.extend(p.get("symbols") or [])

        inv_sym = _pick_declared_symbol(
            st.get("invalidated_by", ""),
            declared,
            port_syms,
            ("invalidate", "write", "put", "update", "lock", "check", "set"),
        )
        reb_sym = _pick_declared_symbol(
            st.get("rebuilt_by", ""),
            declared,
            port_syms,
            ("rebuild", "render", "compile", "read", "get", "load", "build"),
        )
        if not inv_sym or not reb_sym:
            continue

        struct_id = st["id"]
        base_auth = st.get("derived_from", "").strip() or struct_id
        top_auth = base_auth if base_auth not in seen_top_auth else f"{base_auth}#{struct_id}"
        seen_top_auth.add(top_auth)
        top_rows.append("\t".join([struct_id, top_auth, inv_sym, reb_sym, ev_rel]))

        dom_ids = []
        for fid in st.get("leaves") or []:
            if "#" in fid:
                dom_id = fid.split("#", 1)[0]
                if dom_id not in dom_ids:
                    dom_ids.append(dom_id)
        for dom_id in dom_ids:
            dom_seen = seen_dom_auth.setdefault(dom_id, set())
            dom_auth = base_auth if base_auth not in dom_seen else f"{base_auth}#{struct_id}"
            dom_seen.add(dom_auth)
            by_domain.setdefault(dom_id, []).append("\t".join([struct_id, dom_auth, inv_sym, reb_sym, ev_rel]))

    return top_rows, by_domain


def _render_top_design(plan: dict, waves: list) -> str:
    sym_map = {q["id"]: q["quote"] for q in plan["symptom"]["user_quotes"]}
    leaf_by_sym = {q["id"]: [] for q in plan["symptom"]["user_quotes"]}
    dom_by_leaf = {}
    for d in plan["domains"]:
        for lf in d["leaves"]:
            fid = f"{d['id']}#{lf['id']}"
            dom_by_leaf[fid] = d["responsibility"]
            for sid in lf["symptom_ids"]:
                if sid in leaf_by_sym:
                    leaf_by_sym[sid].append(fid)

    adrs = plan.get("adrs", [])

    def fix_path_for(sid: str) -> str:
        lf_ids = leaf_by_sym.get(sid, [])
        lf_set = set(lf_ids)
        paths = []
        for adr in adrs:
            if set(adr.get("leaves", [])) & lf_set:
                entry = f"{adr['id']}: {adr['decision']}"
                if entry not in paths:
                    paths.append(entry)
        if not paths:
            for fid in lf_ids:
                resp = dom_by_leaf.get(fid, "")
                if resp and resp not in paths:
                    paths.append(resp)
        return _md_cell("；".join(paths) if paths else plan["why"])

    d1_rows = "\n".join(
        f"| {sid} | {_md_cell(quote)} | {fix_path_for(sid)} | {', '.join(f'`{fid}`' for fid in (leaf_by_sym.get(sid) or ['-']))} |"
        for sid, quote in sym_map.items()
    )

    adr_blocks = []
    for adr in adrs:
        risk = "高风险" if adr.get("high_risk") else "常规"
        rejs = "；".join(
            f"{_md_cell(alt['option'])}（否决理由：{_md_cell(alt['reason'])}）"
            for alt in adr.get("rejected_alternatives", [])
        )
        lvs = ", ".join(f"`{fid}`" for fid in adr.get("leaves", []))
        adr_blocks.append(
            f"### {adr['id']}：{adr['title']}（{risk}）\n\n"
            f"- **决策**：{adr['decision']}\n"
            f"- **否决备选方案**：{rejs}\n"
            f"- **权衡**：{adr['tradeoff']}\n"
            f"- **承载叶**：{lvs}\n"
        )

    arch = plan["architecture"]
    mod_port_rows = []
    for mod in arch.get("modules", []):
        mop = _OP_BADGE.get(mod.get("op", "keep"), mod.get("op", ""))
        mlvs = ", ".join(f"`{x}`" for x in mod.get("leaves", [])) or "-"
        for port in mod.get("ports", []):
            pop = _OP_BADGE.get(port.get("op", "keep"), port.get("op", ""))
            plvs = ", ".join(f"`{x}`" for x in port.get("leaves", [])) or mlvs
            syms = ", ".join(f"`{s}`" for s in port.get("symbols", []))
            brk = "BREAKING" if port.get("breaking") else "compat"
            mod_port_rows.append(
                f"| `{mod['id']}` (`{mop}`) | `{mod['path_prefix']}` | `{port['name']}` (`{pop}`, {brk}) | "
                f"{_md_cell(port['signature'])} | {syms} | {plvs} |"
            )

    edge_rows = []
    for edge in arch.get("edges", []):
        eop = _OP_BADGE.get(edge.get("op", "keep"), edge.get("op", ""))
        elvs = ", ".join(f"`{x}`" for x in edge.get("leaves", [])) or "-"
        edge_rows.append(
            f"| `{edge['from']} -> {edge['to']}` | `{eop}` | `{_md_cell(edge['contract'])}` | {_md_cell(edge['reason'])} | {elvs} |"
        )

    ownership_rows = []
    for st in arch.get("state_ownership", []):
        sop = _OP_BADGE.get(st.get("op", "keep"), st.get("op", ""))
        slvs = ", ".join(f"`{x}`" for x in st.get("leaves", [])) or "-"
        ownership_rows.append(
            f"| `{st['id']}` | `{st['kind']}` | `{sop}` | `{_md_cell(st['carrier'])}` | `{st['owner_module']}` | "
            f"{_md_cell(st['derived_from'])} | {_md_cell(st['invalidated_by'])} | {_md_cell(st['rebuilt_by'])} | {slvs} |"
        )

    core_logic = plan["core_logic"]
    seq_blocks = []
    for seq in core_logic.get("sequences", []):
        fork = seq["fork"]
        parts = "、".join(seq.get("participants", []))
        prefix_txt = "；".join(f"`{s['from']} -> {s['to']}`: {s['action']}" for s in seq.get("shared_prefix", [])) or "无"
        suffix_txt = "；".join(f"`{s['from']} -> {s['to']}`: {s['action']}" for s in seq.get("shared_suffix", [])) or "无"
        b_before = "；".join(
            f"`{s['from']} -> {s['to']}`: {s['action']}" + (f"（{s['note']}）" if s.get("note") else "")
            for s in fork.get("branch_before", [])
        )
        b_after = "；".join(
            f"`{s['from']} -> {s['to']}`: {s['action']}" + (f"（{s['note']}）" if s.get("note") else "")
            for s in fork.get("branch_after", [])
        )
        lvs = ", ".join(f"`{x}`" for x in seq.get("leaves", []))
        seq_blocks.append(
            f"#### 时序分叉 {seq['id']}：{seq['title']}\n\n"
            f"- **参与者**：{parts} | **等价性**：`{fork['equivalence']}` | **承载叶**：{lvs}\n"
            f"- **共享前置（shared_prefix）**：{prefix_txt}\n"
            f"- **分叉点（divergence_point）**：{fork['divergence_point']}\n\n"
            f"| 维度 | 变更前（Before） | 变更后（After） |\n|---|---|---|\n"
            f"| 守卫条件 | {_md_cell(fork['guard_before'])} | {_md_cell(fork['guard_after'])} |\n"
            f"| 控制流分支 | {_md_cell(b_before)} | {_md_cell(b_after)} |\n\n"
            f"- **共享收尾（shared_suffix）**：{suffix_txt}\n"
        )

    sm_blocks = []
    for sm in core_logic.get("state_machines", []):
        invs = "\n".join(f"  - {inv}" for inv in sm.get("invariants", []))
        tr_rows = []
        for tr in sm.get("transitions", []):
            top = _OP_BADGE.get(tr.get("op", "keep"), tr.get("op", ""))
            fp = tr["failure_post"]
            flvs = ", ".join(f"`{x}`" for x in tr.get("leaves", [])) or "-"
            tr_rows.append(
                f"| `{tr['id']}` (`{top}`) | `{tr['from_state']} -> {tr['to_state']}` | "
                f"`{_md_cell(tr['event'])}` / {_md_cell(tr['guard'])} / {_md_cell(tr['action'])} | "
                f"{_md_cell(fp['disk'])} | {_md_cell(fp['memory'])} | {_md_cell(fp['retry'])} | {flvs} |"
            )
        sm_blocks.append(
            f"#### 状态机 {sm['id']}：{sm['title']}\n\n"
            f"- **状态集**：{', '.join('`' + s + '`' for s in sm.get('states', []))}\n"
            f"- **不变量**：\n{invs}\n\n"
            f"| 转移 | 状态迁移 | 事件 / 守卫 / 动作 | 异常后置 disk | 异常后置 memory | 异常后置 retry | 承载叶 |\n"
            f"|---|---|---|---|---|---|---|\n"
            + "\n".join(tr_rows)
            + "\n"
        )

    dependents = {d["id"]: [] for d in plan["domains"]}
    for d in plan["domains"]:
        for dep in d.get("depends_on", []):
            dep_dom = dep.split("#", 1)[0]
            if dep_dom in dependents and d["id"] not in dependents[dep_dom]:
                dependents[dep_dom].append(d["id"])

    d2_rows = []
    for d in plan["domains"]:
        deps = "、".join(d.get("depends_on", [])) if d.get("depends_on") else "无"
        rev = "、".join(dependents.get(d["id"], [])) if dependents.get(d["id"]) else "无"
        d2_rows.append(
            f"| {d['id']} | {_md_cell(d['responsibility'])} | {deps} | {rev} | {_md_cell(d['interface'])} | {_md_cell(d['forbidden'])} |"
        )

    d3_rows = []
    for w, fids in waves:
        prereq = "S5 主动审阅 --ack 签字与首日红在档" if w == 1 else f"W{w - 1} 前置叶完成落账"
        d3_rows.append(f"| W{w} | {' ∥ '.join(fids)} | 拓扑波次自动推导与触碰集合单 | {prereq} |")

    touch_lines = []
    for d in plan["domains"]:
        for lf in d["leaves"]:
            touch_lines.append(f"- `{d['id']}#{lf['id']}`：{', '.join('`' + t + '`' for t in lf['touches'])}")

    forbid_lines = [
        f"- 禁止依赖边 `{e['from']} -> {e['to']}`：{e.get('reason', '')}"
        for e in arch.get("forbidden_edges", [])
    ] or ["- 无额外禁止依赖边"]

    contract_lines = [
        f"- [{c['id']}] ({c['kind']}, witness={c.get('witness', 'test')}) {c.get('title', '')}：当 {c.get('when', '')}，则 {c.get('then', '')}"
        for c in plan["contracts"]
    ]

    strict_txt = "开启（闭合拓扑拦截未声明跨模块暗边）" if arch.get("strict_edges") else "关闭"
    edge_table = (
        "| 依赖边 | Op | 契约 | 理由 | 承载叶 |\n|---|---|---|---|---|\n" + "\n".join(edge_rows)
        if edge_rows
        else "- 无显式跨模块依赖边增量"
    )
    logic_parts = []
    if seq_blocks:
        logic_parts.append("\n".join(seq_blocks))
    if sm_blocks:
        logic_parts.append("\n".join(sm_blocks))

    return (
        f"# Design: {plan['change']}\n\n"
        f"## D1 症状与修法\n\n"
        f"| 症状编号 | 用户原话 | 修法路径 | 承载叶 |\n|---|---|---|---|\n{d1_rows}\n\n"
        f"## ADR 架构决策记录\n\n"
        + "\n".join(adr_blocks)
        + "\n## 架构组件端口与状态主权增量\n\n"
        f"- **strict_edges**：{strict_txt}\n\n"
        f"### 模块与端口增量\n\n"
        f"| 模块 (Op) | 路径前缀 | 端口 (Op / Breaking) | 签名 | 公开符号 | 承载叶 |\n|---|---|---|---|---|---|\n"
        + "\n".join(mod_port_rows)
        + "\n\n### 依赖边增量\n\n"
        + edge_table
        + "\n\n### 状态主权表（Authority / Projection）\n\n"
        f"| 状态ID | 类型 | Op | 载体 | 承载模块 | derived_from | invalidated_by | rebuilt_by | 承载叶 |\n|---|---|---|---|---|---|---|---|---|\n"
        + "\n".join(ownership_rows)
        + "\n\n## 核心逻辑增量（时序分叉与状态机异常三态）\n\n"
        + "\n".join(logic_parts)
        + "\n## D2 域表\n\n"
        f"| 域 | 职责 | 依赖 | 被依赖方 | 接口面 | 禁止 |\n|---|---|---|---|---|---|\n"
        + "\n".join(d2_rows)
        + "\n\n## D3 波次表\n\n"
        f"| 波次 | 工作项 | 并发与合单依据 | 解锁前置 |\n|---|---|---|---|\n"
        + "\n".join(d3_rows)
        + "\n\n## D4 合并规则\n\n### 叶级精确写面\n\n"
        + "\n".join(touch_lines)
        + "\n\n### 架构禁止依赖边\n\n"
        + "\n".join(forbid_lines)
        + "\n\n## D5 三级验收\n\n"
        f"- 一级直译症状锚：`{plan['symptom']['anchor_test']['command']}`（首日红日志 `{plan['symptom']['anchor_test']['red_log']}`）\n"
        f"- 域级规格验收：各域 `specs/*/spec.md` 场景与 `acceptance/claims.tsv` 双向闭合\n"
        f"- 叶级三锚验收：每叶绑定正锚、负锚与非测试消费者锚并经 `leaf done` 落账\n\n"
        f"## 约束\n\n"
        + "\n".join(contract_lines)
        + "\n"
    )


def _render_explicit_spec_doc(spec_obj: dict, title: str = None) -> str:
    parts = []
    if title:
        parts.append(f"# {title}\n")
    purpose = str(spec_obj.get("purpose", "")).strip()
    if purpose:
        parts.append(f"## Purpose\n\n{purpose}\n")
    for sec in spec_obj.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        kind = str(sec.get("kind", "ADDED")).strip() or "ADDED"
        parts.append(f"## {kind} Requirements\n")
        for req in sec.get("requirements") or []:
            if not isinstance(req, dict):
                continue
            rname = str(req.get("name", "")).strip()
            rstmt = str(req.get("statement", "")).strip()
            parts.append(f"### Requirement: {rname}\n\n{rstmt}\n")
            for sc in req.get("scenarios") or []:
                if not isinstance(sc, dict):
                    continue
                sname = str(sc.get("name", "")).strip()
                swhen = str(sc.get("when", "")).strip()
                sthen = str(sc.get("then", "")).strip()
                sc_lines = [
                    f"#### Scenario: {sname}\n",
                    f"- **WHEN** {swhen}",
                    f"- **THEN** {sthen}",
                ]
                for and_item in sc.get("and") or []:
                    if isinstance(and_item, str) and and_item.strip():
                        sc_lines.append(f"- **AND** {and_item.strip()}")
                parts.append("\n".join(sc_lines) + "\n")
    return "\n".join(parts)


def _render_top_spec(plan: dict) -> str:
    orch_spec = plan.get("orchestration_spec")
    if isinstance(orch_spec, dict) and orch_spec.get("sections"):
        return _render_explicit_spec_doc(orch_spec, title="orchestration Specification")
    top_contracts = [c for c in plan["contracts"] if c.get("domain", "-") in ("", "-")]
    blocks = [
        f"# orchestration Specification\n\n"
        f"#### Scenario: 单一计划真源签字驱动与波次收束\n"
        f"- 当 `{plan['change']}` 通过逻辑计划签字且首日红日志在档\n"
        f"- 则各域按拓扑依赖与触碰集合单推进，并在全部契约绿灯后进入独立终审\n"
    ]
    for c in top_contracts:
        blocks.append(
            f"\n#### Scenario: {c.get('title', c['id'])} [{c['id']}]\n"
            f"- 当 {c.get('when', '执行契约校验')}\n"
            f"- 则 {c.get('then', '满足契约断言')}\n"
        )
    return "".join(blocks)


def _render_top_tasks(plan: dict, waves: list, proven: set, f_checked=None) -> str:
    f_checked = f_checked or set()
    mermaid_edges = []
    for idx, (w, fids) in enumerate(waves):
        node = f'W{w}["W{w}: {", ".join(fids)}"]'
        if idx == 0:
            mermaid_edges.append(f'  W0["W0: 逻辑计划签字与首日红"] --> {node}')
        else:
            prev_w = waves[idx - 1][0]
            mermaid_edges.append(f"  W{prev_w} --> {node}")
    last_w = waves[-1][0] if waves else 0
    mermaid_edges.append(f'  W{last_w} --> WF["F1-F4 收尾门禁"]')

    dom_lines = []
    for idx, d in enumerate(plan["domains"], 1):
        all_done = all(f"{d['id']}#{lf['id']}" in proven for lf in d["leaves"])
        mark = "x" if all_done else " "
        prefix = d["id"].split("-", 1)[0] if "-" in d["id"] else f"{idx:02d}"
        dom_lines.append(
            f"- [{mark}] {prefix} 域 changes/{d['id']}/：{d['responsibility']} —— 验证：bash scripts/validate.sh leaf status openspec/changes/{plan['change']}"
        )

    f_gates = plan.get("f_gates", {})
    roots = f_gates.get("allowed_roots") or ["openspec", "scripts", "tests"]
    excludes = " ".join(f"':!{r}'" for r in roots)
    f1_cmd = f_gates.get("f1_command") or f"test -z \"$(git diff --name-only HEAD -- . {excludes})\""
    f2_cmd = f_gates.get("f2_command") or f"bash scripts/validate.sh review openspec/changes/{plan['change']} && bash scripts/validate.sh witness openspec/changes/{plan['change']}"
    f3_cmd = f_gates.get("f3_command") or f"bash scripts/validate.sh claims openspec/changes/{plan['change']} f && bash scripts/validate.sh verify openspec/changes/{plan['change']} f"
    f4_cmd = f_gates.get("f4_command") or f"bash scripts/validate.sh review openspec/changes/{plan['change']}"
    f_lines = [
        f"- [{'x' if 'F1' in f_checked else ' '}] F1 基线外零改动：写面仅允许 {', '.join(roots)} —— 验证：{f1_cmd}",
        f"- [{'x' if 'F2' in f_checked else ' '}] F2 全量门禁：结构审查与见证校验全绿 —— 验证：{f2_cmd}",
        f"- [{'x' if 'F3' in f_checked else ' '}] F3 DoD 逐条：直译锚转绿、承诺表与独立验证放行 —— 验证：{f3_cmd}",
        f"- [{'x' if 'F4' in f_checked else ' '}] F4 归档待裁：生成完成导览并停于法定停点待用户明示 —— 验证：{f4_cmd}",
    ]

    return (
        "<!-- 只编排：本文件仅列域与收尾项；启动门：逻辑执行计划签字且首日红在档；波次=汇报分组，解锁=依赖入 main -->\n\n"
        "```mermaid\ngraph TD\n"
        + "\n".join(mermaid_edges)
        + "\n```\n\n"
        + "\n".join(dom_lines)
        + "\n"
        + "\n".join(f_lines)
        + "\n"
    )


def _render_orchestration(plan: dict, waves: list, existing_notes: list) -> str:
    wave_desc = "；".join(f"W{w}({', '.join(fids)})" for w, fids in waves)
    notes = existing_notes or [f"- 编译初始化：从唯一计划真源 `{plan['change']}` 单向生成物理 OpenSpec 产物。"]
    return (
        f"# ORCHESTRATION: {plan['change']}\n\n"
        f"## 一、结论\n\n{plan['why']}；全流程经签字快照锁与无状态喂食器驱动：{wave_desc}。\n\n"
        f"## 二、编排四问\n\n"
        f"- **次序**：{wave_desc}，按前置满足与 `touches` 连通分量合单并发派发。\n"
        f"- **授权**：每单严格限制于叶 `touches` 白名单，禁止触犯 `forbidden_edges`。\n"
        f"- **凭据**：一律经 `osmp done` / `leaf done` 凭运行器事件写入 `acceptance/ledger.tsv`。\n"
        f"- **释放**：任一工单落账后运行 `osmp step` 纯函数重算就绪集当场续派。\n\n"
        f"## 三、明细\n\n详见 [design.md](design.md)（D1–D5）与 `LOGICAL_PLAN.html` 四视图。\n\n"
        f"## 四、台账\n\n"
        + "\n".join(notes)
        + "\n"
    )


def _render_claims_tsv(plan: dict, proven: set, cdir=None) -> str:
    total_leaves = sum(len(d["leaves"]) for d in plan["domains"])
    sym_red = str(((plan.get("symptom") or {}).get("anchor_test") or {}).get("red_log") or "").strip()
    rows = [CLAIMS_HEAD_12]
    for c in plan["contracts"]:
        dom = c.get("domain", "-")
        cap = c.get("capability", "gates")
        spec_rel = (
            "specs/orchestration/spec.md"
            if dom in ("", "-")
            else f"changes/{dom}/specs/{cap}/spec.md"
        )
        wit = c.get("witness", "test")
        lf = c.get("leaf", "-")
        if wit == "unjudged":
            state = "green" if (lf == "-" and len(proven) == total_leaves and total_leaves > 0) or lf in proven else "pending"
        else:
            state = "green" if lf in proven else "pending"
        cid = str(c["id"])
        red_log = str(c.get("red_log", "-") or "-")
        if red_log == "-" and cdir is not None:
            per_claim_red = f"acceptance/red/{cid}.log"
            if (cdir / per_claim_red).is_file():
                red_log = per_claim_red
            elif state == "green" and sym_red and sym_red != "-" and (cdir / sym_red).is_file():
                red_log = sym_red
        mutation = str(c.get("mutation", "-") or "-")
        if mutation == "-" and cdir is not None:
            for ext in (".diff", ".patch"):
                cand_mut = f"acceptance/mutations/{cid}{ext}"
                if (cdir / cand_mut).is_file():
                    mutation = cand_mut
                    break
        rows.append("\t".join([
            cid,
            c["kind"],
            spec_rel,
            state,
            lf,
            c.get("test", "-"),
            c.get("command", "-"),
            red_log,
            mutation,
            c.get("require", "-"),
            c.get("forbid", "-"),
            wit,
        ]))
    return "\n".join(rows) + "\n"


def _render_domain_files(plan: dict, dom: dict, dependents_map: dict, proven: set, repo: Path, derived_rows=None) -> dict:
    dom_id = dom["id"]
    deps = "、".join(dom.get("depends_on", [])) if dom.get("depends_on") else "无"
    rev = "、".join(dependents_map.get(dom_id, [])) if dependents_map.get(dom_id) else "无"
    proposal = (
        f"# Proposal: {dom_id}\n\n"
        f"## Why\n\n{dom.get('milestone') or dom['responsibility']}：{dom['responsibility']}\n\n"
        f"## What Changes\n\n"
        + "\n".join(f"- `{lf['id']}`：{lf['goal']}" for lf in dom["leaves"])
        + "\n\n## 边界与依赖\n\n"
        f"- 依赖：{deps}\n"
        f"- 被依赖方：{rev}\n"
        f"- 接口面：{dom['interface']}\n"
        f"- 禁止：{dom['forbidden']}\n"
    )
    design = (
        f"# Design: {dom_id}\n\n"
        f"{dom.get('design_notes') or dom['responsibility']}\n\n"
        + "\n".join(
            f"- `{lf['id']}` 触碰集：{', '.join('`' + t + '`' for t in lf['touches'])}"
            for lf in dom["leaves"]
        )
        + "\n"
    )

    cap = dom.get("capability", "gates")
    explicit_dom_specs = dom.get("specs")
    if isinstance(explicit_dom_specs, dict) and isinstance(explicit_dom_specs.get(cap), dict) and explicit_dom_specs[cap].get("sections"):
        spec_text = _render_explicit_spec_doc(explicit_dom_specs[cap], title=None)
    else:
        dom_contracts = [c for c in plan["contracts"] if c.get("domain") == dom_id]
        spec_blocks = [f"# {cap}：{dom_id}\n"]
        if dom_contracts:
            for c in dom_contracts:
                spec_blocks.append(
                    f"\n#### Scenario: {c.get('title', c['id'])} [{c['id']}]\n"
                    f"- 当 {c.get('when', '触发该域契约路径')}\n"
                    f"- 则 {c.get('then', '契约正负断言成立')}\n"
                )
        else:
            spec_blocks.append(
                f"\n#### Scenario: {dom_id} 域边界与叶级三锚闭合\n"
                f"- 当执行 `{dom_id}` 域内叶任务与验证命令\n"
                f"- 则全部正锚与负锚用例均通过且不越出写面边界\n"
            )
        spec_text = "".join(spec_blocks)

    task_lines = []
    closure_rows = []
    for lf in dom["leaves"]:
        fid = f"{dom_id}#{lf['id']}"
        mark = "x" if fid in proven else " "
        touches_str = "、".join(lf["touches"])
        prereq_tokens = []
        for dep in lf.get("depends_on", []):
            if "#" in dep:
                d_part, l_part = dep.split("#", 1)
                prereq_tokens.append(l_part if d_part == dom_id else dep)
            else:
                prereq_tokens.append(dep)
        prereq_part = f" ⇥ {' ∧ '.join(prereq_tokens)}" if prereq_tokens else ""
        pos_str = "、".join(lf["anchors"]["pos"])
        neg_str = "、".join(lf["anchors"]["neg"])
        cons_str = lf["anchors"]["consumer"]
        task_lines.append(
            f"- [{mark}] {lf['id']} {lf['goal']}；写面 {touches_str}{prereq_part} —— 验证：{lf['verify']}（正锚：{pos_str}）；负锚：{neg_str}；消费者锚：{cons_str}"
        )
        crow = _derive_closure_row(lf, repo)
        if crow:
            closure_rows.append(crow)

    d_rows = list(derived_rows or [])
    files = {
        f"changes/{dom_id}/proposal.md": proposal,
        f"changes/{dom_id}/design.md": design,
        f"changes/{dom_id}/specs/{cap}/spec.md": spec_text,
        f"changes/{dom_id}/tasks.md": "\n".join(task_lines) + "\n",
        f"changes/{dom_id}/acceptance/closure.tsv": CLOSURE_HEAD + ("\n" + "\n".join(closure_rows) if closure_rows else "") + "\n",
        f"changes/{dom_id}/acceptance/derived.tsv": DERIVED_HEAD + ("\n" + "\n".join(d_rows) if d_rows else "") + "\n",
    }
    return files, closure_rows


def compile_change(change_dir, repo_root=None, f_checked=None) -> tuple:
    """从 Plan IR 单向确定性编译物理 OpenSpec 文件并写入 .osmp/compiled-manifest.json。"""
    cdir = Path(change_dir).resolve()
    lines = []
    if not (cdir / "plan.json").is_file() and not (cdir / "plan.yaml").is_file():
        fail(lines, f"compile:未找到 plan.json 或 plan.yaml ({cdir})", "compile:计划缺失")
        return 1, lines

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        fail(lines, f"compile:计划解析失败 {exc}", "compile:计划缺失")
        return 1, lines

    repo = _infer_repo_root(cdir, repo_root)
    v_rc, v_lines = plan_ir.validate_plan(plan, repo_root=str(repo), change_dir=str(cdir))
    if v_rc != 0:
        lines.extend(v_lines)
        return 1, lines

    if plan_ir.is_v3_plan(plan):
        ok(lines, f"compile:{plan['change']} v3 轻量计划校验通过（零重文档手工台账派生）", "compile:编译完成")
        return 0, lines

    proven = proven_leaves(cdir)
    waves = _compute_waves(plan)
    existing_notes = _read_existing_ledger_notes(cdir / "ORCHESTRATION.md")
    top_derived_rows, dom_derived_map = _derive_projection_rows(plan, repo)

    dependents_map = {d["id"]: [] for d in plan["domains"]}
    for d in plan["domains"]:
        for dep in d.get("depends_on", []):
            dep_dom = dep.split("#", 1)[0]
            if dep_dom in dependents_map and d["id"] not in dependents_map[dep_dom]:
                dependents_map[dep_dom].append(d["id"])

    generated = {
        "proposal.md": _render_top_proposal(plan),
        "design.md": _render_top_design(plan, waves),
        "specs/orchestration/spec.md": _render_top_spec(plan),
        "tasks.md": _render_top_tasks(plan, waves, proven, f_checked=f_checked),
        "ORCHESTRATION.md": _render_orchestration(plan, waves, existing_notes),
        "acceptance/claims.tsv": _render_claims_tsv(plan, proven, cdir=cdir),
    }

    all_closure_rows = []
    for dom in plan["domains"]:
        dom_files, dom_crows = _render_domain_files(
            plan, dom, dependents_map, proven, repo, derived_rows=dom_derived_map.get(dom["id"], [])
        )
        generated.update(dom_files)
        all_closure_rows.extend(dom_crows)

    generated["acceptance/closure.tsv"] = (
        CLOSURE_HEAD + ("\n" + "\n".join(all_closure_rows) if all_closure_rows else "") + "\n"
    )
    generated["acceptance/derived.tsv"] = (
        DERIVED_HEAD + ("\n" + "\n".join(top_derived_rows) if top_derived_rows else "") + "\n"
    )

    manifest_files = {}
    for rel, content in sorted(generated.items()):
        target = cdir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        raw = content.encode("utf-8")
        target.write_bytes(raw)
        manifest_files[rel] = _sha256_bytes(raw)

    manifest = {
        "semantic_sha256": plan_ir.semantic_hash(plan),
        "files": manifest_files,
    }
    osmp_dir = cdir / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    (osmp_dir / "compiled-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    ok(lines, f"compile:{plan['change']} 已生成 {len(manifest_files)} 份派生文件", "compile:编译完成")
    return 0, lines


def check_drift(change_dir) -> tuple:
    """校验已编译物理产物是否与当前 Plan IR 及编译清单一致，拦截人工私改派生文件（✗R36）。"""
    cdir = Path(change_dir).resolve()
    lines, bad = [], 0
    manifest_path = cdir / ".osmp" / "compiled-manifest.json"
    if not manifest_path.is_file():
        fail(lines, "compile:缺少 .osmp/compiled-manifest.json", "compile:清单缺失")
        return 1, lines

    if not (cdir / "plan.json").is_file() and not (cdir / "plan.yaml").is_file():
        fail(lines, "compile:缺少 plan.json 或 plan.yaml", "compile:计划缺失")
        return 1, lines

    plan = plan_ir.load_plan(str(cdir))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    current_sha = plan_ir.semantic_hash(plan)
    if manifest.get("semantic_sha256") != current_sha:
        bad += fail(lines, "compile:计划真源已修改但尚未重新编译", "compile:真源未重编")

    for rel, expected_sha in sorted(manifest.get("files", {}).items()):
        fpath = cdir / rel
        if not fpath.is_file():
            bad += fail(lines, f"compile:派生文件被手改或缺失 {rel} (✗R36)", "compile:派生文件被手改")
            continue
        if _sha256_file(fpath) != expected_sha:
            if rel == "ORCHESTRATION.md":
                expected_orch = _render_orchestration(plan, _compute_waves(plan), _read_existing_ledger_notes(fpath))
                if fpath.read_text(encoding="utf-8", errors="replace") == expected_orch:
                    continue
            bad += fail(lines, f"compile:派生文件被手改或缺失 {rel} (✗R36)", "compile:派生文件被手改")

    if not bad:
        ok(lines, "compile:派生文件零手改漂移", "compile:零漂移")
    return (1 if bad else 0), lines


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) < 2 or args[0] not in ("compile", "check-drift"):
        print("usage: plan_compile.py <compile|check-drift> <change-dir> [--repo DIR]")
        return 2
    subcmd, change_dir = args[0], args[1]
    repo = None
    if "--repo" in args:
        idx = args.index("--repo")
        if idx + 1 >= len(args):
            print("usage: plan_compile.py <compile|check-drift> <change-dir> [--repo DIR]")
            return 2
        repo = args[idx + 1]
    if subcmd == "compile":
        rc, lines = compile_change(change_dir, repo_root=repo)
    else:
        rc, lines = check_drift(change_dir)
    print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
