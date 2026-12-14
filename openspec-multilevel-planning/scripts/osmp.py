#!/usr/bin/env python3
"""无状态单按钮步进喂食器与五重反模式交单围栏（⚙ osmp）。

核心铁律：严禁创建或读取任何 state.json 持久状态指针；一切状态仅由磁盘契约真源、签字锁、台账与 Git Tree 纯函数幂等推导。
"""
import ast
import datetime
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import antipattern  # noqa: E402
import comments  # noqa: E402
import leaf  # noqa: E402
import logical_view  # noqa: E402
import plan_compile  # noqa: E402
import plan_ir  # noqa: E402
import witness  # noqa: E402
from verdict import fail, ok  # noqa: E402

ROUND_RE = re.compile(r"^round-(\d+)\.md$")
RED_MARKER_RE = re.compile(r"failed|FAIL|AssertionError")

STEP_TASK_ROUTING = {
    "OMEGA_PLAN_REPAIR": (
        "OMEGA",
        None,
        "主代理履行 Ω 规划职责：按诊断处方建立或修复 plan.json 契约真源（广域代码探查可分派只读子代理），完成后重跑 osmp step。",
    ),
    "OMEGA_DRIFT_RECONCILE": (
        "OMEGA",
        None,
        "主代理履行 Ω 编排职责：禁止手改派生文件（✗R36）；请还原被手改的派生文件或执行 osmp compile 同步真源后重跑 osmp step。",
    ),
    "HUMAN_SIGN_CHECKPOINT": (
        "HUMAN_VIA_OMEGA",
        None,
        "法定停点（◉）：主代理仅履行 Ω 职责——可先分派独立只读子代理完成 S5 round-1 语义审查，再引导人类审阅 LOGICAL_PLAN.html 四视图；未获人类确认严禁代跑 osmp sign。",
    ),
    "HUMAN_DRIFT_RULING": (
        "HUMAN_VIA_OMEGA",
        None,
        "法定停点（◉）：已签字契约发生漂移（✗R29）；主代理作为 Ω 须回退未授权契约改动，或呈交人类确认后重签 osmp sign，严禁静默重签。",
    ),
    "SUBAGENT_DAY1_RED": (
        "SUBAGENT",
        "implement",
        "一般情况下主代理仅履行 Ω 职责：请分派 implement 子代理补齐或复跑首日直译症状红锚并将失败原文落盘红日志（禁止 mock 被测模块 ✗R14/R33），Ω 核验后重跑 osmp step。",
    ),
    "SUBAGENT_IMPLEMENTATION": (
        "SUBAGENT",
        "implement",
        "一般情况下主代理仅履行 Ω 编排职责，严禁亲自编写工单叶代码；请按九要素派发令并发分派 implement 子代理（每张 WORK_ORDER 一名），回收五段战报并完成五查与轮间集成后重跑 osmp step。",
    ),
    "SUBAGENT_READONLY_AUDIT": (
        "SUBAGENT",
        "readonly-auditor",
        "主代理仅履行 Ω 职责，严禁主代理或原实施子代理自证放行（✗R35/R39）；请分派全新独立只读审计子代理（≠实施者、无历史上下文）按冻结包络在隔离目录实测，由 Ω 原文落盘 REPORT_TARGET 后重跑 osmp step。",
    ),
    "OMEGA_GATE_TRIAGE": (
        "OMEGA",
        None,
        "主代理履行 Ω 裁决职责：按归因三分定位收尾门禁失败——属产品或测试缺口的分派 implement 子代理修复并重走独立终审，属台账或注释范围漏项的按规补齐后重跑 osmp step。",
    ),
    "HUMAN_ARCHIVE_CHECKPOINT": (
        "HUMAN_VIA_OMEGA",
        None,
        "法定停点（◉）：主代理作为 Ω 完成运行层亲验后，呈交 DoD 与独立终审放行凭据待人类明示确认；未获明示严禁私自执行 F4 openspec archive。",
    ),
}


def _routing_header(state_line: str, task_type: str, guidance_override: str = None) -> list:
    role, subagent, default_guidance = STEP_TASK_ROUTING[task_type]
    header = [
        state_line,
        f"NEXT_TASK_TYPE: {task_type}",
        f"EXECUTOR_ROLE: {role}",
    ]
    if subagent:
        header.append(f"RECOMMENDED_SUBAGENT: {subagent}")
    header.append(f"OMEGA_GUIDANCE: {guidance_override or default_guidance}")
    return header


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
    return Path.cwd().resolve()


def _rel_change(change_dir: Path, repo: Path) -> str:
    try:
        return str(change_dir.resolve().relative_to(repo.resolve())).replace("\\", "/")
    except ValueError:
        return str(change_dir)


def _locate_symptom_test_file(command: str, repo: Path) -> str:
    direct = re.search(r"(tests/[A-Za-z0-9_./-]+\.py)\b", command)
    if direct and (repo / direct.group(1)).is_file():
        return direct.group(1)
    for mod_match in re.finditer(r"\b(tests(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\b", command):
        parts = mod_match.group(1).split(".")
        for end in range(len(parts), 1, -1):
            candidate = "/".join(parts[:end]) + ".py"
            if (repo / candidate).is_file():
                return candidate
    if direct:
        return direct.group(1)
    return ""


def _compute_symptom_ast_hashes(repo: Path, rel_file: str, test_cases: list) -> dict:
    if not rel_file or not (repo / rel_file).is_file():
        return {"test_file": rel_file, "cases": {}}
    text = (repo / rel_file).read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {"test_file": rel_file, "cases": {c: "SYNTAX_ERROR" for c in test_cases}}

    wanted = set(test_cases)
    cases = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in wanted:
            dumped = ast.dump(node, include_attributes=False)
            cases[node.name] = _sha256_bytes(dumped.encode("utf-8"))
    return {"test_file": rel_file, "cases": cases}


def _git_dirty_files(repo: Path) -> list:
    top_proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=repo, capture_output=True, text=True,
    )
    if top_proc.returncode != 0:
        return []
    git_top = Path(top_proc.stdout.strip()).resolve()
    st_proc = subprocess.run(
        ["git", "status", "--porcelain", "-uall", "--", "."],
        cwd=repo, capture_output=True, text=True,
    )
    if st_proc.returncode != 0:
        return []

    dirty = []
    for raw_line in st_proc.stdout.splitlines():
        if len(raw_line) < 4:
            continue
        path_part = raw_line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip()
        path_part = path_part.strip('"')
        abs_path = (git_top / path_part).resolve()
        try:
            rel = str(abs_path.relative_to(repo.resolve())).replace("\\", "/")
        except ValueError:
            continue
        if "__pycache__" in rel.split("/") or rel.endswith((".pyc", ".DS_Store")):
            continue
        if rel not in dirty:
            dirty.append(rel)
    return sorted(dirty)


def _snapshot_file_hashes(repo: Path, rel_paths: list) -> dict:
    hashes = {}
    for rel in rel_paths:
        fpath = repo / rel
        if fpath.is_file():
            hashes[rel] = _sha256_file(fpath)
    return hashes


def _append_diagnostics_log(cdir: Path, diag_lines: list):
    if not diag_lines:
        return
    osmp_dir = cdir / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    log_path = osmp_dir / "diagnostics.log"
    with open(log_path, "a", encoding="utf-8") as handle:
        for ln in diag_lines:
            handle.write(ln + "\n")


def _format_with_diagnosis(header_lines: list, verdict_lines: list) -> str:
    diag = antipattern.diagnose_lines(verdict_lines)
    body = list(header_lines)
    if diag:
        body.append("DIAGNOSIS:")
        body.extend(diag)
    elif verdict_lines:
        body.extend(verdict_lines)
    return "\n".join(body) + "\n"


def _ensure_audit_artifacts(cdir: Path, plan: dict, sha: str, proven: set) -> tuple:
    """幂等准备或复用完成期反模式报告与 M'' 冻结审核包络，确保重复 osmp step 输出逐字节相等。"""
    ver_dir = cdir / "acceptance" / "verification"
    ver_dir.mkdir(parents=True, exist_ok=True)
    existing_rounds = []
    for p in ver_dir.iterdir():
        m = ROUND_RE.match(p.name)
        if m and p.is_file():
            existing_rounds.append(int(m.group(1)))
    next_round = (max(existing_rounds) + 1) if existing_rounds else 1

    stamp_file = cdir / ".osmp" / "audit-stamp.json"
    state_key = f"{sha}:{next_round}:{','.join(sorted(proven))}"
    comp_path = cdir / "acceptance" / "anti-patterns.tsv"
    env_path = ver_dir / f"envelope-{next_round}.md"

    cached = {}
    if stamp_file.is_file():
        try:
            cached = json.loads(stamp_file.read_text(encoding="utf-8"))
        except ValueError:
            cached = {}

    if cached.get("state_key") != state_key or not comp_path.is_file():
        diag_log = cdir / ".osmp" / "diagnostics.log"
        logs = [str(diag_log)] if diag_log.is_file() else []
        antipattern.report(str(cdir), logs=logs, name=plan["change"])

    comp_sha = _sha256_file(comp_path)

    all_touches = []
    for d in plan["domains"]:
        for lf in d["leaves"]:
            for t in lf["touches"]:
                if t not in all_touches:
                    all_touches.append(t)

    unjudged_contracts = [
        f"[{c['id']}] {c.get('title', '')} ({c.get('test', '')})"
        for c in plan["contracts"]
        if c.get("witness") == "unjudged"
    ]
    unjudged_note = (
        "；人工/独立审者待判项：" + "、".join(unjudged_contracts)
        if unjudged_contracts
        else "；全部注册 unjudged 反模式与边界条件无退化"
    )
    contract_ids = ", ".join(f"[{c['id']}]" for c in plan["contracts"])
    env_text = (
        f"# 审核包络 r{next_round}（{plan['change']} F 收尾独立终审，由 osmp 自动冻结）\n\n"
        f"- changed: {', '.join(all_touches)}\n"
        f"- invariants:\n"
        f"  - a 首日直译症状锚（`{plan['symptom']['anchor_test']['command']}`）由首日红转绿且无被测模块 mock\n"
        f"  - b 契约条款 {contract_ids} 正负锚、变异击杀与生产消费者闭环全部成立{unjudged_note}\n"
        f"  - c 架构禁止依赖边零违例、约束性注释全部登记见证、写面不越出 allowed_roots\n"
        f"  - d 必答一问（{plan['symptom']['must_answer_no']['question']}）实测回答为「不会」\n"
        f"- exclusions: 归档命令（openspec archive 属法定停点待用户明示）\n"
        f"- probe-budget: 只读验证与最小公共入口探针至多 8 条\n"
        f"- stop: 不变量 a-d 全部附带 exit 码实测凭据，frontier 为空且绑定 completion 报告 SHA-256\n"
    )
    if not env_path.is_file() or env_path.read_text(encoding="utf-8") != env_text:
        env_path.write_text(env_text, encoding="utf-8")
    env_sha = _sha256_file(env_path)

    (cdir / ".osmp").mkdir(parents=True, exist_ok=True)
    stamp_file.write_text(
        json.dumps({"state_key": state_key, "round": next_round, "comp_sha": comp_sha, "env_sha": env_sha}, indent=2) + "\n",
        encoding="utf-8",
    )
    return next_round, env_path, env_sha, comp_path, comp_sha


def _check_f_gates(cdir: Path, repo: Path, plan: dict) -> tuple:
    """检查 verify f 与全部收尾门是否已通过；返回 (settled_bool, failure_lines)。"""
    ver_proc = subprocess.run(
        [sys.executable, os.path.join(SCRIPTS_DIR, "verify.py"), str(cdir), "f"],
        cwd=repo, capture_output=True, text=True,
    )
    if ver_proc.returncode != 0:
        return False, []

    gate_failures = []
    for script_name, extra in (
        ("witness.py", []),
        ("comments.py", ["--root", str(repo)]),
        ("closure.py", []),
        ("claims.py", ["f"]),
    ):
        proc = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS_DIR, script_name), str(cdir), *extra],
            cwd=repo, capture_output=True, text=True,
        )
        if proc.returncode != 0:
            for ln in (proc.stdout + "\n" + proc.stderr).splitlines():
                if ln.startswith("FAIL "):
                    gate_failures.append(ln)
            if not gate_failures:
                gate_failures.append(f"FAIL {script_name} exit={proc.returncode} [osmp:收尾门禁未过]")

    _check_forbidden_edges(repo, plan, gate_failures)
    _check_architecture_refinement(repo, plan, plan_compile.proven_leaves(cdir), gate_failures)
    return (len(gate_failures) == 0), gate_failures


def cmd_step(change_dir, repo_root=None) -> tuple:
    """单按钮纯函数状态推导与动作投喂，返回 (rc, lines, rendered_output)。"""
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rel_cdir = _rel_change(cdir, repo)
    lines = []

    if not (cdir / "plan.json").is_file() and not (cdir / "plan.yaml").is_file():
        fail(lines, f"osmp:未找到 plan.json 或 plan.yaml ({rel_cdir})", "osmp:计划缺失")
        out = _format_with_diagnosis(_routing_header("STATE: S2_PLAN_BLOCKED", "OMEGA_PLAN_REPAIR"), lines)
        return 1, lines, out

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        fail(lines, f"osmp:计划解析失败 {exc}", "osmp:计划缺失")
        out = _format_with_diagnosis(_routing_header("STATE: S2_PLAN_BLOCKED", "OMEGA_PLAN_REPAIR"), lines)
        return 1, lines, out

    v_rc, v_lines = plan_ir.validate_plan(plan, repo_root=str(repo), change_dir=str(cdir))
    if v_rc != 0:
        lines.extend(v_lines)
        _append_diagnostics_log(cdir, lines)
        out = _format_with_diagnosis(_routing_header("STATE: S2_PLAN_BLOCKED", "OMEGA_PLAN_REPAIR"), lines)
        return 1, lines, out

    lock_info = logical_view.lock_status_of(cdir, plan=plan)
    sha = lock_info["current_sha256"]

    if lock_info["status"] == "UNSIGNED":
        plan_compile.compile_change(str(cdir), repo_root=str(repo))
        logical_view.render_html(str(cdir))
        checkpoints = plan_ir.derive_review_checkpoints(plan)
        ok(lines, "osmp:等待人类在 LOGICAL_PLAN.html 逐项勾选审阅焦点并签字", "osmp:待签字检查点")
        out = "\n".join([
            *_routing_header("STATE: S5_HUMAN_CHECKPOINT (UNSIGNED)", "HUMAN_SIGN_CHECKPOINT"),
            f"CHANGE: {plan['change']}",
            f"SEMANTIC_SHA256: {sha}",
            f"REVIEW_CHECKPOINTS: {len(checkpoints)}",
            f"LOGICAL_PLAN_HTML: {rel_cdir}/LOGICAL_PLAN.html",
            f"ACTION_REQUIRED: 请在浏览器打开 {rel_cdir}/LOGICAL_PLAN.html 逐项勾选全部 {len(checkpoints)} 项审阅焦点以解锁含 --ack 的签字命令：",
            f"  bash scripts/validate.sh osmp sign {rel_cdir} --sha256 {sha} --ack <在网页审阅台全选解锁>",
        ]) + "\n"
        return 0, lines, out

    if lock_info["status"] == "DRIFTED":
        logical_view.render_html(str(cdir))
        checkpoints = plan_ir.derive_review_checkpoints(plan)
        locked_ack = lock_info.get("locked_ack_digest") or "<缺失>"
        fail(
            lines,
            f"osmp:签字快照漂移 锁定={lock_info['locked_sha256'][:12]} 当前={sha[:12]} ack={locked_ack[:8]} (✗R29)",
            "osmp:签字快照漂移",
        )
        _append_diagnostics_log(cdir, lines)
        header = [
            *_routing_header("STATE: S5_HUMAN_CHECKPOINT (DRIFTED)", "HUMAN_DRIFT_RULING"),
            f"CHANGE: {plan['change']}",
            f"LOCKED_SHA256: {lock_info['locked_sha256']}",
            f"CURRENT_SHA256: {sha}",
            f"REVIEW_CHECKPOINTS: {len(checkpoints)}",
            f"LOGICAL_PLAN_HTML: {rel_cdir}/LOGICAL_PLAN.html",
            f"RECOVER_OR_RESIGN: 请在 {rel_cdir}/LOGICAL_PLAN.html 重新勾选全部 {len(checkpoints)} 项审阅焦点以解锁 --ack 并重签：",
            f"  bash scripts/validate.sh osmp sign {rel_cdir} --sha256 {sha} --ack <在网页审阅台全选解锁>",
        ]
        return 1, lines, _format_with_diagnosis(header, lines)

    # 已签字且语义哈希一致：先核对派生文件是否被手改漂移
    d_rc, d_lines = plan_compile.check_drift(str(cdir))
    if d_rc != 0:
        lines.extend(d_lines)
        _append_diagnostics_log(cdir, lines)
        return 1, lines, _format_with_diagnosis(
            _routing_header("STATE: S2_PLAN_BLOCKED (COMPILED_DRIFT)", "OMEGA_DRIFT_RECONCILE"),
            lines,
        )

    # 校验首日直译红锚在档
    red_rel = plan["symptom"]["anchor_test"]["red_log"]
    red_path = cdir / red_rel
    if not red_path.is_file() or not RED_MARKER_RE.search(red_path.read_text(encoding="utf-8", errors="replace")):
        fail(lines, f"osmp:首日直译红日志缺失或不含失败标记 {red_rel} (✗R33)", "osmp:首日红缺失")
        _append_diagnostics_log(cdir, lines)
        return 1, lines, _format_with_diagnosis(
            _routing_header("STATE: S5_AWAIT_DAY1_RED", "SUBAGENT_DAY1_RED"),
            lines,
        )

    proven = plan_compile.proven_leaves(cdir)
    total_leaves = sum(len(d["leaves"]) for d in plan["domains"])

    if len(proven) < total_leaves:
        ready = logical_view.ready_work_orders(plan, proven_set=proven)
        forbids = [
            f"{e['from']} -X-> {e['to']} ({e.get('reason', '')})"
            for e in plan["architecture"].get("forbidden_edges", [])
        ]
        forbid_text = "; ".join(forbids) if forbids else "none"

        out_lines = [
            *_routing_header("STATE: S6_EXECUTING", "SUBAGENT_IMPLEMENTATION"),
            "DISPATCH_WORK_ORDERS",
            f"change: {plan['change']}",
            f"progress_leaves: {len(proven)}/{total_leaves}",
            f"parallel_width: {len(ready)}",
        ]
        for wo in ready:
            out_lines.append(f"WORK_ORDER: {wo['wo_id']}")
            out_lines.append("  task_type: SUBAGENT_IMPLEMENTATION")
            out_lines.append("  executor_role: SUBAGENT")
            out_lines.append("  recommended_subagent: implement")
            out_lines.append(f"  leaves: {', '.join(wo['leaves'])}")
            if wo["shared_touches"]:
                out_lines.append(f"  merged_shared_touches: {', '.join(wo['shared_touches'])}")
            out_lines.append(f"  touches_whitelist: {', '.join(wo['touches'])}")
            out_lines.append(f"  forbidden_edges: {forbid_text}")
            out_lines.append("  leaf_contracts:")
            for lf in wo["leaf_details"]:
                out_lines.append(f"    - {lf['full_id']}: {lf['goal']}")
                out_lines.append(f"      verify: {lf['verify']}")
                out_lines.append(
                    f"      anchors: pos={','.join(lf['anchors']['pos'])} | neg={','.join(lf['anchors']['neg'])} | consumer={lf['anchors']['consumer']}"
                )
            out_lines.append(f"  submit_command: bash scripts/validate.sh osmp done {rel_cdir} --order {wo['wo_id']}")
        ok(lines, f"osmp:派发 {len(ready)} 张无交集原子工单", "osmp:工单派发")
        return 0, lines, "\n".join(out_lines) + "\n"

    # 全部叶已完成：若完成期报告已在盘则先核终审与 F 门，避免改写已放行轮次绑定的哈希
    comp_path = cdir / "acceptance" / "anti-patterns.tsv"
    settled, gate_failures = _check_f_gates(cdir, repo, plan) if comp_path.is_file() else (False, [])
    if settled:
        comp_sha = _sha256_file(comp_path)
        plan_compile.compile_change(str(cdir), repo_root=str(repo), f_checked={"F1", "F2", "F3"})
        logical_view.render_html(str(cdir))
        ok(lines, f"osmp:{plan['change']} F1-F3 全绿，达归档法定停点", "osmp:可归档")
        out = "\n".join([
            *_routing_header("STATE: F_READY_TO_ARCHIVE", "HUMAN_ARCHIVE_CHECKPOINT"),
            f"CHANGE: {plan['change']}",
            f"PROVEN_LEAVES: {len(proven)}/{total_leaves}",
            f"COMPLETION_REPORT: acceptance/anti-patterns.tsv sha256={comp_sha}",
            "STOP_POINT: ◉ DoD 与独立终审全部放行；归档（F4 openspec archive）属法定停点，请呈交用户明示确认。",
        ]) + "\n"
        return 0, lines, out

    if gate_failures:
        lines.extend(gate_failures)
        _append_diagnostics_log(cdir, gate_failures)
        return 1, lines, _format_with_diagnosis(
            _routing_header("STATE: F_GATES_FAILED", "OMEGA_GATE_TRIAGE"),
            gate_failures,
        )

    next_round, env_path, env_sha, comp_path, comp_sha = _ensure_audit_artifacts(cdir, plan, sha, proven)

    env_rel = f"acceptance/verification/{env_path.name}"
    comp_rel = "acceptance/anti-patterns.tsv"
    ok(lines, f"osmp:待独立审者执行 round-{next_round} 终审", "osmp:待独立审计")
    audit_guidance = None
    if next_round > 1:
        audit_guidance = (
            f"主代理仅履行 Ω 职责（严禁自审 ✗R35/R39）：若 round-{next_round - 1} 存在成立的 frontier 阻塞项且尚未修复，"
            "请先分派 implement 子代理完成先红后绿修复（或由 Ω 在台账记明驳回反证），"
            "再分派全新独立只读审计子代理按本轮冻结包络实测并落盘 REPORT_TARGET 后重跑 osmp step。"
        )
    out = "\n".join([
        *_routing_header("STATE: S6_INDEPENDENT_AUDIT", "SUBAGENT_READONLY_AUDIT", guidance_override=audit_guidance),
        f"CHANGE: {plan['change']}",
        f"AUDIT_ROUND: round-{next_round}",
        *([f"PRIOR_AUDIT_ROUND: round-{next_round - 1}"] if next_round > 1 else []),
        f"ENVELOPE_POINTER: {env_rel} sha256={env_sha}",
        f"COMPLETION_POINTER: {comp_rel} sha256={comp_sha}",
        f"REPORT_TARGET: {rel_cdir}/acceptance/verification/round-{next_round}.md",
        "AUDITOR_INSTRUCTION: 请派发独立只读审者（≠实施者）按冻结包络逐项实测并落盘报告，随后再次运行 osmp step。",
    ]) + "\n"
    return 0, lines, out


def cmd_sign(change_dir, given_sha: str, given_ack: str = None, repo_root=None) -> tuple:
    """人类在审阅台确认焦点后，凭 --sha256 与 --ack 双凭证签字锁定快照与红锚。"""
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    lines = []

    plan = plan_ir.load_plan(str(cdir))
    v_rc, v_lines = plan_ir.validate_plan(plan, repo_root=str(repo), change_dir=str(cdir))
    if v_rc != 0:
        lines.extend(v_lines)
        return 1, lines

    actual_sha = plan_ir.semantic_hash(plan)
    if (given_sha or "").strip().lower() != actual_sha.lower():
        fail(
            lines,
            f"osmp:签字哈希不符 传入={(given_sha or '')[:12]} 当前={actual_sha[:12]}",
            "osmp:签字哈希不符",
        )
        return 1, lines

    expected_ack = plan_ir.review_ack_digest(plan)
    clean_ack = (given_ack or "").strip().lower()
    if not clean_ack or clean_ack != expected_ack.lower():
        fail(
            lines,
            f"osmp:审阅焦点未确认 请在 LOGICAL_PLAN.html 勾选全部审阅焦点以解锁 --ack 并重签（传入={clean_ack[:12] or '<空>'}） (✗R42)",
            "osmp:审阅焦点未确认",
        )
        return 1, lines

    anchor = plan["symptom"]["anchor_test"]
    red_path = cdir / anchor["red_log"]
    has_valid_red = red_path.is_file() and bool(
        RED_MARKER_RE.search(red_path.read_text(encoding="utf-8", errors="replace"))
    )
    if not has_valid_red:
        proc = subprocess.run(
            anchor["command"],
            shell=True, cwd=repo, capture_output=True, text=True,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        )
        combined = proc.stdout + ("\n" if proc.stdout and proc.stderr else "") + proc.stderr
        if proc.returncode == 0 or not RED_MARKER_RE.search(combined):
            fail(
                lines,
                f"osmp:首日直译症状锚未红（exit={proc.returncode}），禁止签字放行假锚 (✗R33)",
                "osmp:首日锚未红",
            )
            return 1, lines
        red_path.parent.mkdir(parents=True, exist_ok=True)
        red_path.write_text(combined, encoding="utf-8")

    sym_file = _locate_symptom_test_file(anchor["command"], repo)
    sym_ast = _compute_symptom_ast_hashes(repo, sym_file, anchor["test_cases"])
    baseline_dirty = _snapshot_file_hashes(repo, _git_dirty_files(repo))

    lock_data = {
        "change": plan["change"],
        "semantic_sha256": actual_sha,
        "ack_digest": expected_ack,
        "signed_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "symptom_ast": sym_ast,
        "baseline_dirty_hashes": baseline_dirty,
    }
    osmp_dir = cdir / ".osmp"
    osmp_dir.mkdir(parents=True, exist_ok=True)
    (osmp_dir / "plan.lock.json").write_text(
        json.dumps(lock_data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    plan_compile.compile_change(str(cdir), repo_root=str(repo))
    logical_view.render_html(str(cdir))
    ok(lines, f"osmp:已签字锁定 {plan['change']} ({actual_sha[:12]} ack={expected_ack[:12]})", "osmp:签字完成")
    return 0, lines


def _module_py_files(repo: Path, path_prefix: str) -> list:
    target = repo / path_prefix
    if target.is_file() and target.suffix == ".py":
        return [target]
    if target.is_dir():
        return sorted(target.rglob("*.py"))
    return []


def _module_matches_import(imp_name: str, dst_prefix: str, src_file: Path = None, repo: Path = None) -> bool:
    clean = dst_prefix.replace("\\", "/").strip("/")
    if clean.endswith(".py"):
        clean = clean[:-3]
    if clean.endswith("/__init__"):
        clean = clean[:-9]
    dotted = clean.replace("/", ".")
    stem = dotted.rsplit(".", 1)[-1]
    if imp_name == dotted or imp_name.startswith(dotted + "."):
        return True
    if "." not in dotted and (imp_name == stem or imp_name.startswith(stem + ".")):
        return True
    if src_file is not None and repo is not None:
        try:
            dst_no_ext = (repo / clean).resolve()
            src_dir = src_file.resolve().parent
            rel = dst_no_ext.relative_to(src_dir).as_posix().replace("/", ".")
            if rel and (imp_name == rel or imp_name.startswith(rel + ".")):
                return True
        except ValueError:
            pass
    return False


def _iter_py_imports(fpath: Path, repo: Path) -> list:
    text = fpath.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []

    try:
        rel_dir_parts = list(fpath.resolve().relative_to(repo.resolve()).parent.parts)
    except ValueError:
        rel_dir_parts = []

    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, [alias.name]))
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level and node.level > 0:
                up = node.level - 1
                if up <= len(rel_dir_parts):
                    prefix = ".".join(rel_dir_parts[: len(rel_dir_parts) - up])
                    base = f"{prefix}.{base}".strip(".") if prefix or base else ""
            cands = [base] if base else []
            for alias in node.names:
                if alias.name != "*":
                    cands.append(f"{base}.{alias.name}".strip("."))
            if cands:
                found.append((node.lineno, cands))
    return sorted(found, key=lambda item: item[0])


def _collect_exported_symbols(py_files: list) -> set:
    symbols = set()

    def scan_stmts(stmts):
        for node in stmts:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                symbols.add(node.name)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    for name in ast.walk(tgt):
                        if isinstance(name, ast.Name):
                            symbols.add(name.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                symbols.add(node.target.id)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    symbols.add(alias.asname or alias.name.split(".", 1)[0])
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name != "*":
                        symbols.add(alias.asname or alias.name)
            elif isinstance(node, ast.If):
                scan_stmts(node.body)
                scan_stmts(node.orelse)
            elif isinstance(node, ast.Try):
                scan_stmts(node.body)
                for h in node.handlers:
                    scan_stmts(h.body)
                scan_stmts(node.orelse)
                scan_stmts(node.finalbody)
            elif isinstance(node, ast.With):
                scan_stmts(node.body)

    for fpath in py_files:
        text = fpath.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        scan_stmts(tree.body)
    return symbols


def _check_forbidden_edges(repo: Path, plan: dict, lines: list) -> int:
    modules = {m["id"]: m for m in plan["architecture"].get("modules", [])}
    forbidden = plan["architecture"].get("forbidden_edges", [])
    bad = 0
    for edge in forbidden:
        src_mod = modules.get(edge.get("from"))
        dst_mod = modules.get(edge.get("to"))
        if not src_mod or not dst_mod:
            continue
        dst_prefix = dst_mod["path_prefix"]
        for fpath in _module_py_files(repo, src_mod["path_prefix"]):
            rel = str(fpath.relative_to(repo)).replace("\\", "/")
            for lineno, cands in _iter_py_imports(fpath, repo):
                if any(_module_matches_import(c, dst_prefix, fpath, repo) for c in cands):
                    bad += fail(
                        lines,
                        f"osmp:触犯禁止依赖边 {rel}:{lineno} ({edge['from']} -> {edge['to']}: {edge.get('reason', '')}) (✗R02)",
                        "osmp:触犯禁止依赖边",
                    )
    return bad


def _check_architecture_refinement(repo: Path, plan: dict, candidate_proven: set, lines: list) -> int:
    """以 AST 核验删除边清零、strict_edges 未声明跨模块暗边与端口公开符号兑现（✗R43）。"""
    arch = plan.get("architecture") or {}
    modules_list = [m for m in arch.get("modules", []) if isinstance(m, dict) and m.get("id")]
    modules = {m["id"]: m for m in modules_list}
    edges = [e for e in arch.get("edges", []) if isinstance(e, dict)]
    forbidden = [e for e in arch.get("forbidden_edges", []) if isinstance(e, dict)]
    proven_set = set(candidate_proven or ())
    bad = 0

    for edge in edges:
        if edge.get("op") != "remove":
            continue
        edge_leaves = set(edge.get("leaves") or [])
        if not edge_leaves or not edge_leaves.issubset(proven_set):
            continue
        src_id, dst_id = edge.get("from"), edge.get("to")
        src_mod, dst_mod = modules.get(src_id), modules.get(dst_id)
        if not src_mod or not dst_mod:
            continue
        dst_prefix = dst_mod["path_prefix"]
        for fpath in _module_py_files(repo, src_mod["path_prefix"]):
            rel = str(fpath.relative_to(repo)).replace("\\", "/")
            for lineno, cands in _iter_py_imports(fpath, repo):
                if any(_module_matches_import(c, dst_prefix, fpath, repo) for c in cands):
                    bad += fail(
                        lines,
                        f"osmp:删除边残留依赖 {rel}:{lineno} ({src_id} -X-> {dst_id}) (✗R43)",
                        "osmp:删除边残留依赖",
                    )

    if arch.get("strict_edges"):
        forbid_pairs = {(e.get("from"), e.get("to")) for e in forbidden}
        declared_pairs = {(e.get("from"), e.get("to")) for e in edges}
        for src_mod in modules_list:
            if src_mod.get("op") == "remove":
                continue
            src_id = src_mod["id"]
            for fpath in _module_py_files(repo, src_mod["path_prefix"]):
                rel = str(fpath.relative_to(repo)).replace("\\", "/")
                for lineno, cands in _iter_py_imports(fpath, repo):
                    for dst_mod in modules_list:
                        dst_id = dst_mod["id"]
                        if dst_id == src_id:
                            continue
                        if (src_id, dst_id) in forbid_pairs or (src_id, dst_id) in declared_pairs:
                            continue
                        if any(_module_matches_import(c, dst_mod["path_prefix"], fpath, repo) for c in cands):
                            bad += fail(
                                lines,
                                f"osmp:未声明跨模块暗边 {rel}:{lineno} ({src_id} -> {dst_id}) (✗R43)",
                                "osmp:未声明跨模块暗边",
                            )

    for mod in modules_list:
        if mod.get("op") == "remove":
            continue
        py_files = _module_py_files(repo, mod["path_prefix"])
        exported = None
        rel_default = str(py_files[0].relative_to(repo)).replace("\\", "/") if py_files else mod["path_prefix"].replace("\\", "/")
        for port in mod.get("ports") or []:
            if not isinstance(port, dict):
                continue
            pop = port.get("op")
            port_leaves = set(port.get("leaves") or [])
            should_check = (pop in ("add", "modify") and bool(port_leaves) and port_leaves.issubset(proven_set)) or (
                pop == "keep" and len(py_files) > 0
            )
            if not should_check:
                continue
            if exported is None:
                exported = _collect_exported_symbols(py_files)
            for sym in port.get("symbols") or []:
                if sym not in exported:
                    bad += fail(
                        lines,
                        f"osmp:端口符号未兑现 {rel_default}:1 缺少公开符号 {sym} (✗R43)",
                        "osmp:端口符号未兑现",
                    )

    return bad


def _check_symptom_ast_fence(repo: Path, lock: dict, lines: list) -> int:
    sym_lock = lock.get("symptom_ast") or {}
    rel_file = sym_lock.get("test_file", "")
    locked_cases = sym_lock.get("cases") or {}
    if not rel_file or not locked_cases:
        return 0
    fpath = repo / rel_file
    if not fpath.is_file():
        return fail(lines, f"osmp:篡改锁定症状锚 {rel_file}:1 文件被删除 (✗R38)", "osmp:篡改锁定症状锚")
    text = fpath.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return fail(lines, f"osmp:篡改锁定症状锚 {rel_file}:{exc.lineno or 1} 语法损坏 (✗R38)", "osmp:篡改锁定症状锚")

    found = {}
    linenos = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in locked_cases:
            found[node.name] = _sha256_bytes(ast.dump(node, include_attributes=False).encode("utf-8"))
            linenos[node.name] = node.lineno

    bad = 0
    for case_name, expected_digest in sorted(locked_cases.items()):
        actual_digest = found.get(case_name)
        if actual_digest != expected_digest:
            ln = linenos.get(case_name, 1)
            bad += fail(
                lines,
                f"osmp:篡改锁定症状锚 {rel_file}:{ln}::{case_name} (✗R38)",
                "osmp:篡改锁定症状锚",
            )
    return bad


def _matches_whitelist(rel_path: str, whitelist: list) -> bool:
    for item in whitelist:
        norm = item.replace("\\", "/").rstrip("/")
        if rel_path == norm or rel_path.startswith(norm + "/"):
            return True
    return False


def cmd_done(change_dir, order_id: str, repo_root=None) -> tuple:
    """子代理交单五重反模式围栏：写面越界、禁止依赖边、症状锚防篡改、约束注释见证、运行器真实事件。"""
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rel_cdir = _rel_change(cdir, repo)
    lines = []

    plan = plan_ir.load_plan(str(cdir))
    lock_info = logical_view.lock_status_of(cdir, plan=plan)
    if lock_info["status"] != "SIGNED":
        fail(lines, f"osmp:变更未处于有效签字态 ({lock_info['status']})", "osmp:工单不可执行")
        return 1, lines, _format_with_diagnosis([
            "FENCE: REJECTED",
            "NEXT_TASK_TYPE: OMEGA_RESYNC_STEP",
            "EXECUTOR_ROLE: OMEGA",
            "OMEGA_GUIDANCE: 当前变更未处于有效签字态；请交回主代理 Ω 重跑 osmp step 校准状态。",
        ], lines)

    proven = plan_compile.proven_leaves(cdir)
    ready = logical_view.ready_work_orders(plan, proven_set=proven)
    wo = next((item for item in ready if item["wo_id"] == order_id), None)
    if wo is None:
        fail(lines, f"osmp:工单 {order_id} 不在当前就绪派发集中", "osmp:工单不可执行")
        return 1, lines, _format_with_diagnosis([
            "FENCE: REJECTED",
            "NEXT_TASK_TYPE: OMEGA_RESYNC_STEP",
            "EXECUTOR_ROLE: OMEGA",
            "OMEGA_GUIDANCE: 指定工单不在当前就绪派发集中；请交回主代理 Ω 重跑 osmp step 校准派发集。",
        ], lines)

    lock = json.loads((cdir / ".osmp" / "plan.lock.json").read_text(encoding="utf-8"))
    proven_touches_file = cdir / ".osmp" / "proven-touches.json"
    proven_hashes = {}
    if proven_touches_file.is_file():
        try:
            proven_hashes = json.loads(proven_touches_file.read_text(encoding="utf-8"))
        except ValueError:
            proven_hashes = {}
    baseline_hashes = lock.get("baseline_dirty_hashes") or {}
    sym_test_file = (lock.get("symptom_ast") or {}).get("test_file", "")

    bad = 0

    # 围栏 ①：Git 写面白名单（✗R17）
    for dirty_rel in _git_dirty_files(repo):
        if dirty_rel == rel_cdir or dirty_rel.startswith(rel_cdir + "/"):
            continue
        if sym_test_file and dirty_rel == sym_test_file:
            continue
        if _matches_whitelist(dirty_rel, wo["touches"]):
            continue
        cur_hash = _sha256_file(repo / dirty_rel) if (repo / dirty_rel).is_file() else ""
        if cur_hash and (proven_hashes.get(dirty_rel) == cur_hash or baseline_hashes.get(dirty_rel) == cur_hash):
            continue
        bad += fail(
            lines,
            f"osmp:写面越界 {dirty_rel}:1 不属于工单 {order_id} 白名单 (✗R17)",
            "osmp:写面越界",
        )

    # 围栏 ②：架构禁止依赖边（✗R02）
    bad += _check_forbidden_edges(repo, plan, lines)
    bad += _check_architecture_refinement(repo, plan, proven | set(wo["leaves"]), lines)

    # 围栏 ③：已锁定首日症状锚 AST 零篡改（✗R38）
    bad += _check_symptom_ast_fence(repo, lock, lines)

    # 围栏 ④：约束性注释必须登记见证（✗R37）
    c_rc, c_lines = comments.check_change(str(cdir), root=str(repo), files=wo["touches"])
    if c_rc != 0:
        for cln in c_lines:
            if cln.startswith("FAIL "):
                lines.append(cln)
                bad += 1

    if bad:
        _append_diagnostics_log(cdir, lines)
        return 1, lines, _format_with_diagnosis([
            f"FENCE: REJECTED ({order_id})",
            "NEXT_TASK_TYPE: SUBAGENT_FENCE_REPAIR",
            "EXECUTOR_ROLE: SUBAGENT",
            "RECOMMENDED_SUBAGENT: implement",
            "SUBAGENT_GUIDANCE: 实施子代理须在本单白名单内按诊断处方自修违例并重跑 osmp done；若遇契约或跨域阻塞则停下并以五段战报上报主代理 Ω。",
        ], lines)

    # 围栏 ⑤：逐叶调用 leaf.py done 校验真实运行器事件并写台账
    leaf_outputs = []
    for fid in wo["leaves"]:
        dom_id, leaf_id = fid.split("#", 1)
        dom_dir = cdir / "changes" / dom_id
        proc = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS_DIR, "leaf.py"), "done", str(dom_dir), leaf_id, "--cwd", str(repo)],
            cwd=repo, capture_output=True, text=True,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        )
        leaf_outputs.append(proc.stdout.strip())
        if proc.returncode != 0:
            fail(lines, f"osmp:叶 {fid} 验证未通过：{proc.stdout.strip()} {proc.stderr.strip()}", "osmp:叶验证未过")
            _append_diagnostics_log(cdir, lines)
            return 1, lines, _format_with_diagnosis([
                f"FENCE: REJECTED ({order_id})",
                "NEXT_TASK_TYPE: SUBAGENT_FENCE_REPAIR",
                "EXECUTOR_ROLE: SUBAGENT",
                "RECOMMENDED_SUBAGENT: implement",
                "SUBAGENT_GUIDANCE: 实施子代理须在本单白名单内修复失败叶验证并重跑 osmp done；若遇契约或跨域阻塞则停下并以五段战报上报主代理 Ω。",
            ], lines)

    proven_hashes.update(_snapshot_file_hashes(repo, wo["touches"]))
    proven_touches_file.write_text(
        json.dumps(proven_hashes, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    plan_compile.compile_change(str(cdir), repo_root=str(repo))
    logical_view.render_html(str(cdir))
    ok(lines, f"osmp:工单 {order_id} 五重围栏全过并已落账 ({', '.join(wo['leaves'])})", "osmp:交单通过")
    out = (
        f"FENCE: PASSED ({order_id})\n"
        "NEXT_TASK_TYPE: OMEGA_FIVE_CHECKS_AND_STEP\n"
        "EXECUTOR_ROLE: OMEGA\n"
        "OMEGA_GUIDANCE: 本工单已过五重围栏落账：实施子代理请立即输出五段战报交回主代理 Ω（严禁自行续领下一单）；主代理 Ω 完成五查与轮间集成后执行 NEXT 命令。\n"
        f"LEAVES_COMMITTED: {', '.join(wo['leaves'])}\n"
        + "\n".join(leaf_outputs)
        + f"\nNEXT: bash scripts/validate.sh osmp step {rel_cdir}\n"
    )
    return 0, lines, out


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) < 2 or args[0] not in ("step", "sign", "done", "compile", "view", "status"):
        print("usage: osmp.py <step|sign|done|compile|view|status> <change-dir> [--sha256 HEX] [--ack HEX] [--order WO] [--repo DIR]")
        return 2

    subcmd, change_dir = args[0], args[1]
    repo = None
    if "--repo" in args:
        at = args.index("--repo")
        if at + 1 >= len(args):
            return 2
        repo = args[at + 1]

    if subcmd in ("step", "status"):
        rc, _, out = cmd_step(change_dir, repo_root=repo)
        sys.stdout.write(out)
        return rc

    if subcmd == "sign":
        if "--sha256" not in args:
            print("usage: osmp.py sign <change-dir> --sha256 <hex> --ack <hex>")
            return 2
        at = args.index("--sha256")
        if at + 1 >= len(args):
            return 2
        given_sha = args[at + 1]
        given_ack = None
        if "--ack" in args:
            ack_at = args.index("--ack")
            given_ack = args[ack_at + 1] if ack_at + 1 < len(args) else ""
        rc, lines = cmd_sign(change_dir, given_sha, given_ack=given_ack, repo_root=repo)
        sys.stdout.write(_format_with_diagnosis(["SIGN: OK" if rc == 0 else "SIGN: REJECTED"], lines))
        return rc

    if subcmd == "done":
        if "--order" not in args:
            print("usage: osmp.py done <change-dir> --order <WO-id>")
            return 2
        at = args.index("--order")
        if at + 1 >= len(args):
            return 2
        rc, _, out = cmd_done(change_dir, args[at + 1], repo_root=repo)
        sys.stdout.write(out)
        return rc

    if subcmd == "compile":
        rc, lines = plan_compile.compile_change(change_dir, repo_root=repo)
        print("\n".join(lines))
        return rc

    if subcmd == "view":
        rc, lines, _ = logical_view.render_html(change_dir)
        print("\n".join(lines))
        return rc

    return 2


if __name__ == "__main__":
    sys.exit(main())
