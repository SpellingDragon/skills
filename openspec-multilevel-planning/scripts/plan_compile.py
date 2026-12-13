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


def _render_top_design(plan: dict, waves: list) -> str:
    sym_map = {q["id"]: q["quote"] for q in plan["symptom"]["user_quotes"]}
    leaf_by_sym = {q["id"]: [] for q in plan["symptom"]["user_quotes"]}
    for d in plan["domains"]:
        for lf in d["leaves"]:
            for sid in lf["symptom_ids"]:
                if sid in leaf_by_sym:
                    leaf_by_sym[sid].append(f"`{d['id']}#{lf['id']}`")

    d1_rows = "\n".join(
        f"| {sid} | {quote} | 单一真源契约与门禁约束 | {', '.join(leaf_by_sym.get(sid) or ['-'])} |"
        for sid, quote in sym_map.items()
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
            f"| {d['id']} | {d['responsibility']} | {deps} | {rev} | {d['interface']} | {d['forbidden']} |"
        )

    d3_rows = []
    for w, fids in waves:
        prereq = "S5 签字与首日红在档" if w == 1 else f"W{w - 1} 前置叶完成落账"
        d3_rows.append(f"| W{w} | {' ∥ '.join(fids)} | 拓扑波次自动推导与触碰集合单 | {prereq} |")

    touch_lines = []
    for d in plan["domains"]:
        for lf in d["leaves"]:
            touch_lines.append(f"- `{d['id']}#{lf['id']}`：{', '.join('`' + t + '`' for t in lf['touches'])}")

    forbid_lines = [
        f"- 禁止依赖边 `{e['from']} -> {e['to']}`：{e.get('reason', '')}"
        for e in plan["architecture"].get("forbidden_edges", [])
    ] or ["- 无额外禁止依赖边"]

    contract_lines = [
        f"- [{c['id']}] ({c['kind']}, witness={c.get('witness', 'test')}) {c.get('title', '')}：当 {c.get('when', '')}，则 {c.get('then', '')}"
        for c in plan["contracts"]
    ]

    return (
        f"# Design: {plan['change']}\n\n"
        f"## D1 症状与修法\n\n"
        f"| 症状编号 | 用户原话 | 修法路径 | 承载叶 |\n|---|---|---|---|\n{d1_rows}\n\n"
        f"## D2 域表\n\n"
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


def _render_top_spec(plan: dict) -> str:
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


def _render_claims_tsv(plan: dict, proven: set) -> str:
    total_leaves = sum(len(d["leaves"]) for d in plan["domains"])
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
        rows.append("\t".join([
            c["id"],
            c["kind"],
            spec_rel,
            state,
            lf,
            c.get("test", "-"),
            c.get("command", "-"),
            c.get("red_log", "-"),
            c.get("mutation", "-"),
            c.get("require", "-"),
            c.get("forbid", "-"),
            wit,
        ]))
    return "\n".join(rows) + "\n"


def _render_domain_files(plan: dict, dom: dict, dependents_map: dict, proven: set, repo: Path) -> dict:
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

    files = {
        f"changes/{dom_id}/proposal.md": proposal,
        f"changes/{dom_id}/design.md": design,
        f"changes/{dom_id}/specs/{cap}/spec.md": "".join(spec_blocks),
        f"changes/{dom_id}/tasks.md": "\n".join(task_lines) + "\n",
        f"changes/{dom_id}/acceptance/closure.tsv": CLOSURE_HEAD + ("\n" + "\n".join(closure_rows) if closure_rows else "") + "\n",
        f"changes/{dom_id}/acceptance/derived.tsv": DERIVED_HEAD + "\n",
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

    proven = proven_leaves(cdir)
    waves = _compute_waves(plan)
    existing_notes = _read_existing_ledger_notes(cdir / "ORCHESTRATION.md")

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
        "acceptance/claims.tsv": _render_claims_tsv(plan, proven),
    }

    all_closure_rows = []
    for dom in plan["domains"]:
        dom_files, dom_crows = _render_domain_files(plan, dom, dependents_map, proven, repo)
        generated.update(dom_files)
        all_closure_rows.extend(dom_crows)

    generated["acceptance/closure.tsv"] = (
        CLOSURE_HEAD + ("\n" + "\n".join(all_closure_rows) if all_closure_rows else "") + "\n"
    )
    generated["acceptance/derived.tsv"] = DERIVED_HEAD + "\n"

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
        if not fpath.is_file() or _sha256_file(fpath) != expected_sha:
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
