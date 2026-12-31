#!/usr/bin/env python3
"""无状态单按钮步进喂食器与五重反模式交单围栏（⚙ osmp）。

核心铁律：严禁创建或读取任何 state.json 持久状态指针；一切状态仅由磁盘契约真源、签字锁、台账与 Git Tree 纯函数幂等推导。
"""
from __future__ import annotations

import ast
import datetime
import glob
import hashlib
import json
import math
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import antipattern  # noqa: E402
import comments  # noqa: E402
import discovery_engine  # noqa: E402
import ephemeral_engine  # noqa: E402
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
        "一般情况下主代理仅履行 Ω 编排职责，严禁亲自编写工单叶代码；请按九要素派发令并发分派 implement 子代理（每张 WORK_ORDER 一名），并明确要求：① wo_*_verify 禁在 set -e 下裸写 out=\"$(test_cmd)\"（须捕获退出码原样打印输出再退出），验证公共入口与可观测行为而非 grep 私有函数名；② 异步/网络/进程测试须设内部硬超时（<=5-10s）并监听后台任务 panic，IPC/PID 文件须原子写（tmp+replace），发信号前须等就绪屏障；③ 修改共享格式化/转义/序列化前须先核查既有契约与消费者断言（✗R11）；④ 必须等待全部前台/后台验证与 osmp done 彻底完成并确认 exit=0 后再输出五段战报（严禁后台命令未结束即退出）。",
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
    "HUMAN_FUSE_INTERVENTION": (
        "HUMAN_VIA_OMEGA",
        None,
        "法定停点（◉）：同阶段连续失败超 MAX_RETRY=2 触发硬熔断（FUSE_HALTED）；请排查修复根因后使用 --reset-fuse 重置或请人类裁决。",
    ),
    "SUBAGENT_PROBE_SYNTH": (
        "SUBAGENT",
        "probe",
        "主代理仅履行 Ω 职责：请分派 probe 子代理在 Sandbox_ephemeral/harness/ 编写语言原生 probe_slice 与 probe_trace，运行 osmp probe <change-dir> 校准生成 .osmp/probe.json 后重跑 osmp step。",
    ),
    "SUBAGENT_BLIND_ADVERSARY": (
        "SUBAGENT",
        "blind-adversary",
        "主代理仅履行 Ω 职责：按视野隔离包络并发分派 ① blind-adversary 子代理（须以只读 tree-base（BLIND_WORKTREE_ROOT）作为唯一工作根，仅准读 tree-base + plan.json 契约 + probe.json 基线不变量，严禁挂载或读取候选树源码 Tree_cand ✗R47；测试脚本同守内部硬超时、原子写 IPC、就绪屏障后再发信号及禁止 set -e 裸捕获吞输出）写 harness/blind_pbt，② diff-mutator 子代理对 git diff 写 harness/diff_mutator（manifest.json 中 expected_assertion 仅限填写验证器真实输出的断言标记，严禁填入算子描述，无特定标记须置空；已覆盖 Hunk 避免对静态大模板文本逐行刷屏生成低信号冗余变异）；脚本落盘后先执行零熔断预检 osmp check-harness <change-dir> 校验脚本防呆、100% Hunk 覆盖与变异体语法，通过后再运行 osmp synth <change-dir>。",
    ),
    "SUBAGENT_COUNTEREXAMPLE_REPAIR": (
        "SUBAGENT",
        "implement",
        "严禁将代码级调用链、文件行号或执行期反例推给人类审阅！主代理仅履行 Ω 职责：须通过一等命令 osmp reopen <change-dir> --order <WO> [--cascade] 事务化重开违规叶工单（严禁手删 .osmp/proven/*.json 或用 cp -p 挪动/还原下游文件导致 R17 与陈旧 mtime），修复后走 osmp done -> osmp synth 直至反例清零；仅当确需变更原签字高层设计边界（如新增 expected_breaks 或修改 ADR）时，方可回退修订 plan.json 重走规划期高层设计审阅。",
    ),
    "HUMAN_RULING_CHECKPOINT": (
        "HUMAN_VIA_OMEGA",
        None,
        "法定停点（◉）：对抗合成已产出反例（.osmp/counterexamples.json）；请经 osmp review Stage-B 网页裁决台或 osmp rule 逐条裁决 reject / waive（必填理由） / fold_as_law（必填载体与目标锚点），严禁代理代裁（✗R48）。",
    ),
    "SUBAGENT_LAW_INTERNALIZE": (
        "SUBAGENT",
        "implement",
        "主代理仅履行 Ω 职责：请分派 implement 子代理将 fold_as_law 铁律内化进 Tree_cand 生产入口断言/类型可见性或 openspec/topology.json，完成后重跑 osmp step。",
    ),
    "HUMAN_FOLD_CHECKPOINT": (
        "HUMAN_VIA_OMEGA",
        None,
        "法定停点（◉）：全部工单、双树校准与铁律内化均已就绪；请呈交人类明示确认后执行 osmp fold <change-dir> 完成定长状态折叠与零负债沙箱焚毁。",
    ),
    "OMEGA_PLAN_COMPILE": (
        "OMEGA",
        None,
        "主代理履行 Ω 职责：协作缺口已清零且无阻断项，请将已对齐的变更增量/需求编译为 plan.json 后重跑 osmp step。",
    ),
    "HUMAN_OR_OMEGA_MODEL_DECISION": (
        "HUMAN_VIA_OMEGA",
        None,
        "存在未合入研究、候选冲突、过期确认或阻塞取舍；请先通过 osmp model diff/preview/research/contribute 闭合阻断项后再编译或签核。",
    ),
    "OMEGA_MODEL_EXPLORATION": (
        "OMEGA",
        None,
        "先查模型、源码和反例，回答原问题。没有明确的变更意图时保留探索记录，不生成实施计划。",
    ),
    "SUBAGENT_MODEL_RESEARCH": (
        "SUBAGENT",
        None,
        "存在阻塞决策的进行中研究任务；请完成采集与显式合入（或终止）后重跑 osmp step。",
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


def _locate_symptom_test_file(command: str, repo: Path, test_cases=()) -> str:
    direct = re.search(r"(tests/[A-Za-z0-9_./-]+\.py)\b", command)
    if direct and (repo / direct.group(1)).is_file():
        return direct.group(1)
    for mod_match in re.finditer(r"\b(tests(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\b", command):
        parts = mod_match.group(1).split(".")
        for end in range(len(parts), 1, -1):
            candidate = "/".join(parts[:end]) + ".py"
            if (repo / candidate).is_file():
                return candidate
    go_pkg = re.search(r"\bgo\s+test\s+(?:-[^\s]+\s+)*\./([A-Za-z0-9_./-]+)", command)
    if go_pkg:
        pkg_dir = repo / go_pkg.group(1).rstrip("/.")
        if pkg_dir.is_dir():
            for tf in sorted(pkg_dir.glob("*_test.go")):
                txt = tf.read_text(encoding="utf-8", errors="replace")
                if test_cases and all(re.search(rf"\bfunc\s+{re.escape(tc)}\s*\(", txt) for tc in test_cases):
                    return tf.relative_to(repo).as_posix()
    if direct:
        return direct.group(1)
    return ""


def _extract_go_test_case_hashes(text: str, wanted: set) -> tuple:
    clean = _strip_go_comments_preserve_lines(text)
    lines = clean.splitlines()
    found, linenos = {}, {}
    i, n = 0, len(lines)
    while i < n:
        m = re.match(r"^\s*func\s+([A-Za-z_]\w*)\s*\(", lines[i])
        if not m or m.group(1) not in wanted:
            i += 1
            continue
        name = m.group(1)
        start_ln = i + 1
        buf = []
        depth = 0
        opened = False
        while i < n:
            ln_txt = lines[i]
            buf.append(ln_txt)
            opens = ln_txt.count("{")
            closes = ln_txt.count("}")
            if opens > 0:
                opened = True
            depth += opens - closes
            i += 1
            if opened and depth <= 0:
                break
        norm_body = re.sub(r"\s+", " ", "\n".join(buf)).strip()
        found[name] = _sha256_bytes(norm_body.encode("utf-8"))
        linenos[name] = start_ln
    return found, linenos


def _compute_symptom_ast_hashes(repo: Path, rel_file: str, test_cases: list) -> dict:
    if not rel_file or not (repo / rel_file).is_file():
        return {"test_file": rel_file, "cases": {}}
    text = (repo / rel_file).read_text(encoding="utf-8", errors="replace")
    if rel_file.endswith(".go"):
        cases, _ = _extract_go_test_case_hashes(text, set(test_cases))
        return {"test_file": rel_file, "cases": cases}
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
    repo_resolved = repo.resolve()
    st_proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", "status", "--porcelain", "-uall", "--", "."],
        cwd=repo, capture_output=True, text=True,
    )
    if st_proc.returncode != 0:
        return []

    dirty = set()
    for raw_line in st_proc.stdout.splitlines():
        if len(raw_line) < 4:
            continue
        path_part = raw_line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip()
        path_part = path_part.strip('"')
        abs_path = (git_top / path_part).resolve()
        try:
            rel = str(abs_path.relative_to(repo_resolved)).replace("\\", "/")
        except ValueError:
            continue
        if "__pycache__" in rel.split("/") or rel.endswith((".pyc", ".DS_Store")):
            continue
        dirty.add(rel)
    return sorted(dirty)


def _file_state_token(fpath: Path) -> str:
    return _sha256_file(fpath) if fpath.is_file() else "__DELETED__"


def _snapshot_file_hashes(repo: Path, rel_paths: list) -> dict:
    hashes = {}
    for rel in rel_paths:
        hashes[rel] = _file_state_token(repo / rel)
    return hashes


def _load_proven_hashes(proven_touches_file: Path) -> dict:
    if not proven_touches_file.is_file():
        return {}
    try:
        data = json.loads(proven_touches_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _expand_touch_snapshot_targets(repo: Path, touches: list, dirty_files: list, rel_cdir: str = "") -> list:
    norm_touches = [n for n in (logical_view.normalize_touch(t) for t in touches) if n]
    targets = []
    seen = set()

    def add(rel: str):
        if rel and rel not in seen:
            seen.add(rel)
            targets.append(rel)

    for dirty_rel in dirty_files:
        if rel_cdir and (dirty_rel == rel_cdir or dirty_rel.startswith(rel_cdir + "/")):
            continue
        if any(dirty_rel == norm or dirty_rel.startswith(norm + "/") for norm in norm_touches):
            add(dirty_rel)

    for norm in norm_touches:
        if rel_cdir and (norm == rel_cdir or norm.startswith(rel_cdir + "/")):
            continue
        fpath = repo / norm
        if fpath.is_file():
            add(norm)
        elif not fpath.exists():
            prefix = norm + "/"
            if not any(d.startswith(prefix) for d in dirty_files):
                add(norm)

    return targets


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


def _resolved_cli_commands(change_dir, sha: str, ack_token: str = "<在网页图上全选审阅单元解锁>") -> dict:
    """构造绑定真实绝对路径 validate.sh 与 change_dir 的直跑命令字典。"""
    validate_sh_abs = str((Path(SCRIPTS_DIR) / "validate.sh").resolve())
    change_abs = str(Path(change_dir).resolve())
    vq = shlex.quote(validate_sh_abs)
    cq = shlex.quote(change_abs)
    sq = shlex.quote(sha)
    fallback = {
        "validate_sh": validate_sh_abs,
        "change_dir": change_abs,
        "review_cmd": f"bash {vq} osmp review {cq}",
        "sign_cmd": f"bash {vq} osmp sign {cq} --sha256 {sq} --ack {ack_token}",
        "step_cmd": f"bash {vq} osmp step {cq}",
    }
    if hasattr(logical_view, "build_cli_commands"):
        built = logical_view.build_cli_commands(change_abs, sha, ack_token)
        if isinstance(built, dict):
            resolved = dict(fallback)
            for key in ("validate_sh", "change_dir", "review_cmd", "sign_cmd", "step_cmd"):
                val = built.get(key)
                if isinstance(val, str) and val.strip():
                    resolved[key] = val
            return resolved
    return fallback


def _is_v3_change(cdir: Path, force_v3: bool = False) -> bool:
    if force_v3:
        return True
    if (
        (cdir / ".osmp" / "probe.json").is_file()
        or (cdir / ".osmp" / "counterexamples.json").is_file()
        or (cdir / ".osmp" / "v3").is_file()
        or (cdir / ".osmp" / "attempts.jsonl").is_file()
    ):
        return True
    if (cdir / "plan.json").is_file() or (cdir / "plan.yaml").is_file():
        try:
            loaded = plan_ir.load_plan(str(cdir))
        except Exception:
            return False
        return plan_ir.is_v3_plan(loaded)
    return False


def _safe_render_html(cdir: Path) -> None:
    try:
        logical_view.render_html(str(cdir))
    except Exception:
        pass


def _render_v3_cli_output(rc: int, lines: list, out: str) -> str:
    rendered = out if out.endswith("\n") or not out else out + "\n"
    if rc != 0:
        diag = antipattern.diagnose_lines(lines)
        if diag:
            rendered += "DIAGNOSIS:\n" + "\n".join(diag) + "\n"
    return rendered


TRUTH_ENVELOPE_KEYS = (
    "plan_semantic_sha256",
    "ack_digest",
    "base_commit",
    "probe_sha256",
    "cand_tree_sha256",
    "counterexamples_sha256",
)


def active_feedback_of(change_dir, plan_sha: str | None = None) -> dict | None:
    """读取 .osmp/feedback.json；若 items 非空且目标语义哈希匹配 plan_sha 则返回凭证字典。"""
    cdir = Path(change_dir).resolve()
    if plan_sha is None:
        try:
            plan_sha = plan_ir.semantic_hash(plan_ir.load_plan(str(cdir)))
        except Exception:
            return None
    return ephemeral_engine.active_feedback_of(cdir, plan_sha)


def _format_feedback_lines(fb: dict) -> list[str]:
    items = fb.get("items") or []
    out = [
        f"PENDING_FEEDBACK_COUNT: {len(items)}",
        f"FEEDBACK_TARGET_SHA256: {fb.get('target_semantic_sha256', '')}",
    ]
    for idx, item in enumerate(items, start=1):
        fid = str(item.get("id") or f"FB-{idx}")
        uid = str(item.get("unit_id") or "-")
        pid = str(item.get("panel_id") or "-")
        nid = str(item.get("node_id") or "-")
        quote = json.dumps(str(item.get("quote") or ""), ensure_ascii=False)
        body = str(item.get("body") or "")
        out.append(f"  FEEDBACK [{fid}] unit={uid} panel={pid} node={nid} quote={quote} body={body}")
    return out


def _check_truth_envelope_cas(
    cdir: Path,
    repo: Path,
    plan: dict,
    payload_envelope,
    lines: list[str],
    top_payload: dict | None = None,
) -> tuple[bool, list[str]]:
    if payload_envelope is None:
        if not isinstance(top_payload, dict):
            return True, []
        has_plan_ref = "target_semantic_sha256" in top_payload and top_payload.get("target_semantic_sha256") is not None
        has_ce_ref = "counterexamples_sha256" in top_payload and top_payload.get("counterexamples_sha256") is not None
        if not has_plan_ref and not has_ce_ref:
            return True, []
        live = plan_ir.compute_truth_envelope(str(cdir), plan=plan, repo_root=str(repo))
        mismatched = []
        if has_plan_ref and str(top_payload.get("target_semantic_sha256") or "").strip() != str(live.get("plan_semantic_sha256") or ""):
            mismatched.append("plan_semantic_sha256")
        if has_ce_ref and str(top_payload.get("counterexamples_sha256") or "").strip() != str(live.get("counterexamples_sha256") or ""):
            mismatched.append("counterexamples_sha256")
        if mismatched:
            ok_flag = fail(
                lines,
                f"osmp:视图真源过期 请求信封与磁盘实时真源失配（{', '.join(mismatched)}），请刷新审阅台重审 (✗R29)",
                "osmp:视图真源过期",
            ) == 0
            return ok_flag, mismatched
        return True, []

    if not isinstance(payload_envelope, dict):
        ok_flag = fail(
            lines,
            "osmp:视图真源过期 请求信封格式非法（应为 6 键 JSON 对象），请刷新审阅台重审 (✗R29)",
            "osmp:视图真源过期",
        ) == 0
        return ok_flag, ["invalid_envelope"]

    live = plan_ir.compute_truth_envelope(str(cdir), plan=plan, repo_root=str(repo))
    mismatched = [
        key for key in TRUTH_ENVELOPE_KEYS
        if str(payload_envelope.get(key) or "") != str(live.get(key) or "")
    ]
    if mismatched:
        ok_flag = fail(
            lines,
            f"osmp:视图真源过期 请求信封与磁盘实时真源失配（{', '.join(mismatched)}），请刷新审阅台重审 (✗R29)",
            "osmp:视图真源过期",
        ) == 0
        return ok_flag, mismatched
    return True, []


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.tmp.{os.getpid()}.{threading.get_ident()}"
    tmp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, path)


def _pending_feedback_summary(cdir: Path, plan_sha: str) -> dict:
    fb = active_feedback_of(cdir, plan_sha)
    if fb is None:
        return {"count": 0, "items": [], "target_semantic_sha256": ""}
    return {
        "count": len(fb["items"]),
        "items": list(fb["items"]),
        "target_semantic_sha256": str(fb.get("target_semantic_sha256") or ""),
    }


def cmd_feedback(change_dir, feedback_input, repo_root=None) -> tuple[int, list[str], str]:
    """校验 6-Hash 真源信封并原子落盘或清除无状态 .osmp/feedback.json 批注凭证。"""
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    lines: list[str] = []

    try:
        plan = plan_ir.load_plan(str(cdir))
    except Exception as exc:
        lines.append(f"FAIL osmp:计划加载失败 {exc}")
        return 1, lines, "\n".join(["FEEDBACK: REJECTED", *lines]) + "\n"

    v_rc, v_lines = plan_ir.validate_plan(plan, repo_root=str(repo), change_dir=str(cdir))
    if v_rc != 0:
        lines.extend(v_lines)
        return 1, lines, "\n".join(["FEEDBACK: REJECTED", *lines]) + "\n"

    raw = feedback_input
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            lines.append(f"FAIL osmp:批注载荷非法 JSON 解析失败: {exc}")
            return 1, lines, "\n".join(["FEEDBACK: REJECTED", *lines]) + "\n"

    envelope = None
    top_payload = None
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        top_payload = raw
        envelope = raw.get("envelope")
        items = raw.get("items")
    else:
        lines.append("FAIL osmp:批注载荷非法 应为 items 数组或含 items 的对象")
        return 1, lines, "\n".join(["FEEDBACK: REJECTED", *lines]) + "\n"

    cas_ok, _mismatched = _check_truth_envelope_cas(cdir, repo, plan, envelope, lines, top_payload=top_payload)
    if not cas_ok:
        return 1, lines, "\n".join(["FEEDBACK: STALE", *lines]) + "\n"

    if not isinstance(items, list):
        lines.append("FAIL osmp:批注载荷非法 缺少 items 数组")
        return 1, lines, "\n".join(["FEEDBACK: REJECTED", *lines]) + "\n"

    plan_sha = plan_ir.semantic_hash(plan)
    fb_path = cdir / ".osmp" / "feedback.json"

    if len(items) == 0:
        if fb_path.is_file():
            fb_path.unlink()
        _safe_render_html(cdir)
        ok(lines, f"osmp:已清除当前快照未决批注 ({plan['change']} {plan_sha[:12]})", "osmp:批注已清除")
        return 0, lines, "\n".join(["FEEDBACK: CLEARED", *lines]) + "\n"

    norm_items: list[dict] = []
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            lines.append(f"FAIL osmp:批注载荷非法 items[{idx - 1}] 应为对象")
            return 1, lines, "\n".join(["FEEDBACK: REJECTED", *lines]) + "\n"
        body = item.get("body")
        if not isinstance(body, str) or not body.strip():
            lines.append(f"FAIL osmp:批注载荷非法 items[{idx - 1}] 缺少非空 body")
            return 1, lines, "\n".join(["FEEDBACK: REJECTED", *lines]) + "\n"
        norm_items.append({
            "id": str(item.get("id") or f"FB-{idx}").strip() or f"FB-{idx}",
            "unit_id": str(item.get("unit_id") or "").strip(),
            "panel_id": str(item.get("panel_id") or "").strip(),
            "node_id": str(item.get("node_id") or "").strip(),
            "quote": str(item.get("quote") or ""),
            "fingerprint": str(item.get("fingerprint") or "").strip(),
            "body": body.strip(),
        })

    fb_doc = {
        "schema_version": 1,
        "change": plan["change"],
        "target_semantic_sha256": plan_sha,
        "created_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "items": norm_items,
    }
    _atomic_write_json(fb_path, fb_doc)

    lock_path = cdir / ".osmp" / "plan.lock.json"
    if lock_path.is_file():
        try:
            lock_doc = json.loads(lock_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            lock_doc = None
        if isinstance(lock_doc, dict) and str(lock_doc.get("semantic_sha256") or "").strip().lower() == plan_sha.lower():
            lock_path.unlink()

    _safe_render_html(cdir)
    ok(lines, f"osmp:已记录 {len(norm_items)} 条人类原位批注 ({plan['change']} {plan_sha[:12]})", "osmp:批注已记录")
    return 0, lines, "\n".join(["FEEDBACK: RECORDED", *lines]) + "\n"


def _collab_state_path(cdir: Path) -> Path:
    canonical = cdir / discovery_engine.CHANGE_MODEL_DIR_REL / discovery_engine.COLLAB_FILENAME
    if canonical.is_file():
        return canonical
    legacy = cdir / discovery_engine.MODEL_DIR_REL / discovery_engine.COLLAB_FILENAME
    if legacy.is_file():
        return legacy
    return canonical


def _has_collab_state(cdir: Path) -> bool:
    return discovery_engine.has_collaboration_state(cdir)


def _publish_recovery_lines(repo: Path, pub_state: dict | None = None) -> list[str]:
    info = pub_state if isinstance(pub_state, dict) else ephemeral_engine.model_fold.inspect_publish_state(repo)
    needs = bool(info.get("needs_recovery") or info.get("publish_needs_recovery"))
    if not needs:
        return []
    validate_sh_abs = str((Path(SCRIPTS_DIR) / "validate.sh").resolve())
    vq = shlex.quote(validate_sh_abs)
    rq = shlex.quote(str(repo.resolve()))
    lines = ["PUBLISH_NEEDS_RECOVERY: true"]
    pub_id = str(info.get("publish_id") or "").strip()
    if pub_id:
        lines.append(f"PUBLISH_ID: {pub_id}")
    lines.append(f"PUBLISH_RECOVERY_CMD: bash {vq} osmp model recover --root {rq}")
    return lines


def _extract_delta_dict(entry) -> dict | None:
    if not isinstance(entry, dict):
        return None
    if isinstance(entry.get("delta"), dict):
        return entry["delta"]
    if isinstance(entry.get("operations"), list):
        return entry
    return None


def _derive_change_collab_actions(
    cdir: Path,
    repo: Path,
    *,
    candidate_id: str | None = None,
    fuse_halted: bool = False,
) -> tuple[dict, dict]:
    base_model = discovery_engine.load_model(repo, allow_empty=True, validate=False)
    collab_state = discovery_engine.load_collaboration_state(cdir)
    derived = discovery_engine.evaluate_change_readiness(
        base_model,
        collab_state,
        change_dir=cdir,
        root=repo,
        candidate_id=candidate_id,
        fuse_halted=fuse_halted,
    )
    return collab_state, derived


def _check_plan_model_sign_readiness(cdir: Path, repo: Path, plan: dict | None) -> list[tuple[str, str]]:
    """签核期模型准备度与 model_binding 一致性联检；无模型且无协作态的传统计划返回空列表。"""
    mb = plan_ir.plan_model_binding_of(plan) if isinstance(plan, dict) else None
    has_collab = _has_collab_state(cdir)
    if not mb and not has_collab:
        return []

    issues: list[tuple[str, str]] = []
    base_model = None
    collab_state = None
    eff_cands: dict[str, dict] = {}
    selected_cid = str(mb.get("selected_candidate") or "").strip() or None if isinstance(mb, dict) else None
    try:
        base_model = discovery_engine.load_model(repo, allow_empty=True, validate=False)
    except Exception as exc:
        issues.append(("osmp:模型协作未就绪", f"基线模型加载失败: {exc}"))
        return issues

    if has_collab:
        try:
            collab_state = discovery_engine.load_collaboration_state(cdir)
            readiness = discovery_engine.evaluate_change_readiness(
                base_model,
                collab_state,
                change_dir=cdir,
                root=repo,
                candidate_id=selected_cid,
                fuse_halted=False,
            )
            eff_cands = dict(readiness.get("effective_candidates") or {})
            blocker_parts: list[str] = []
            for action in readiness.get("next_actions") or []:
                if action.get("action") == "review_drift" and action.get("blocking"):
                    blocker_parts.append(f"drift:{action.get('findings_count', 0)}")
                if action.get("blocking") and action.get("action") in ("continue_research", "collect_or_terminate"):
                    blocker_parts.append(
                        f"research:{action.get('research_id', '')}({action.get('status', '')}:{action.get('topic', '')})"
                    )
            for merge in readiness.get("pending_research_merges") or []:
                rid = str(merge.get("research_id") or "")
                topic = str(merge.get("topic") or "")
                tag = "late" if merge.get("late_arrival") else "pending_merge"
                blocker_parts.append(f"research:{rid}({tag}:{topic})")
            for conflict in readiness.get("conflicts") or []:
                blocker_parts.append(f"conflict:{conflict.get('code', '')}@{conflict.get('object_id', '')}")
            for ch in readiness.get("challenged_hypotheses") or []:
                blocker_parts.append(f"challenged_hypothesis:{ch.get('contribution_id', '')}")
            for uch in readiness.get("unverified_critical_hypotheses") or []:
                blocker_parts.append(f"unverified_hypothesis:{uch.get('contribution_id', '')}")
            for stale in readiness.get("stale_confirmations") or []:
                blocker_parts.append(f"stale_confirmation:{stale.get('target_id', '')}")
            for bq in readiness.get("blocking_questions") or []:
                blocker_parts.append(f"question:{bq.get('tradeoff_id', '')}:{bq.get('title', '')}")
            drift_rep = readiness.get("drift_report")
            has_blocking_drift = isinstance(drift_rep, dict) and bool(drift_rep.get("has_blocking_drift"))
            if has_blocking_drift and not any(p.startswith("drift:") for p in blocker_parts):
                b_cnt = len(drift_rep.get("blocking_findings") or drift_rep.get("findings") or [])
                blocker_parts.append(f"drift:{b_cnt}")

            is_legacy_handwritten_no_delta = (
                not mb
                and not eff_cands
                and not blocker_parts
                and readiness.get("state") in ("EXPLORATION_REQUIRED", "EXPLORATION_COMPLETE", "READY_TO_COMPILE")
            )
            if not is_legacy_handwritten_no_delta and (blocker_parts or readiness.get("ready_to_compile") is not True):
                detail = "; ".join(blocker_parts) if blocker_parts else str(readiness.get("summary") or readiness.get("state") or "未就绪")
                issues.append((
                    "osmp:模型协作未就绪",
                    f"模型协作尚未就绪 (state={readiness.get('state', '')}): {detail} (✗R42)",
                ))
        except Exception as exc:
            issues.append(("osmp:模型协作未就绪", f"协作态校验失败: {exc} (✗R42)"))

    if isinstance(mb, dict) and str(mb.get("target_revision") or "").strip():
        bound_target_rev = str(mb["target_revision"]).strip()
        try:
            if not eff_cands:
                eff_cands, _src_conflicts = discovery_engine.load_effective_candidates(cdir, collab_state)
            delta_file = cdir / discovery_engine.CHANGE_MODEL_DIR_REL / discovery_engine.DELTA_FILENAME
            cur_delta = None
            if delta_file.is_file():
                disk_delta = discovery_engine.load_delta(cdir)
                disk_cid = str(disk_delta.get("candidate_id") or "").strip()
                if selected_cid is None or not disk_cid or disk_cid == selected_cid:
                    cur_delta = disk_delta
            if cur_delta is None and selected_cid and selected_cid in eff_cands:
                cur_delta = _extract_delta_dict(eff_cands[selected_cid])
            if cur_delta is None and selected_cid is None and len(eff_cands) == 1:
                only_entry = next(iter(eff_cands.values()))
                cur_delta = _extract_delta_dict(only_entry)
            if cur_delta is not None:
                cand_res = discovery_engine.create_candidate(
                    base_model,
                    cur_delta,
                    candidate_id=selected_cid,
                    root=repo,
                    strict_base_revision=False,
                    validate=False,
                )
                cur_target_rev = str(cand_res["candidate_revision"])
                if cur_target_rev != bound_target_rev:
                    issues.append((
                        "osmp:模型绑定漂移",
                        f"plan.model_binding.target_revision ({bound_target_rev[:12]}) 与当前模型目标 ({cur_target_rev[:12]}) 不一致，"
                        f"请先运行 osmp model compile {cdir} 同步 plan.json (✗R29)",
                    ))
        except Exception as exc:
            issues.append((
                "osmp:模型绑定漂移",
                f"无法核对 plan.model_binding 与当前候选目标一致性: {exc} (✗R29)",
            ))
    return issues


def _format_model_collab_blockers(cdir: Path, repo: Path, plan: dict | None = None) -> list[str]:
    mb = plan_ir.plan_model_binding_of(plan) if isinstance(plan, dict) else None
    has_collab = _has_collab_state(cdir)
    if not has_collab and not mb:
        return []
    items: list[str] = []
    state_label = ""
    if has_collab:
        try:
            selected_cid = str(mb.get("selected_candidate") or "").strip() or None if isinstance(mb, dict) else None
            _state, derived = _derive_change_collab_actions(
                cdir,
                repo,
                candidate_id=selected_cid,
                fuse_halted=False,
            )
            state_label = str(derived.get("state") or "")
        except Exception as exc:
            return [f"MODEL_COLLAB_BLOCKERS: 协作态解析失败 ({exc})"]
        for action in derived.get("next_actions") or []:
            if action["action"] == "review_drift" and action.get("blocking"):
                items.append(f"drift:{action['findings_count']}")
            if action.get("blocking") and action["action"] in ("continue_research", "collect_or_terminate"):
                items.append(f"research:{action['research_id']}({action['status']}:{action['topic']})")
        for merge in derived.get("pending_research_merges") or []:
            rid = str(merge.get("research_id") or "")
            topic = str(merge.get("topic") or "")
            tag = "late" if merge.get("late_arrival") else "pending_merge"
            items.append(f"research:{rid}({tag}:{topic})")
        for conflict in derived.get("conflicts") or []:
            items.append(f"conflict:{conflict.get('code', '')}@{conflict.get('object_id', '')}")
        for ch in derived.get("challenged_hypotheses") or []:
            items.append(f"challenged_hypothesis:{ch.get('contribution_id', '')}")
        for stale in derived.get("stale_confirmations") or []:
            items.append(f"stale_confirmation:{stale.get('target_id', '')}")
        for bq in derived.get("blocking_questions") or []:
            items.append(f"question:{bq.get('tradeoff_id', '')}:{bq.get('title', '')}")
        if not items and state_label == "TARGET_DELTA_REQUIRED":
            items.append(f"target_delta_required:{derived.get('selected_candidate') or 'default'}")
    if mb:
        for tag, detail in _check_plan_model_sign_readiness(cdir, repo, plan):
            if tag == "osmp:模型绑定漂移":
                items.append(f"model_binding_drift:{detail}")
    if not items:
        return []
    out = [f"MODEL_COLLAB_BLOCKERS: {len(items)} ({'; '.join(items)})"]
    if state_label:
        out.append(f"MODEL_COLLAB_STATE: {state_label}")
    return out


def _cmd_step_model_discovery(
    cdir: Path,
    repo: Path,
    *,
    pub_state: dict | None = None,
) -> tuple[int, list[str], str]:
    lines: list[str] = []
    try:
        _collab_state, derived = _derive_change_collab_actions(cdir, repo, fuse_halted=False)
    except Exception as exc:
        lines.append(f"FAIL model:协作态加载失败 {exc}")
        out = _format_with_diagnosis(
            _routing_header("STATE: MODEL_DISCOVERY (INVALID)", "HUMAN_OR_OMEGA_MODEL_DECISION"),
            lines,
        )
        return 1, lines, out

    dstate = str(derived.get("state") or "READY_TO_COMPILE")
    guidance_override = None
    if dstate == "READY_TO_COMPILE":
        task_type = "OMEGA_PLAN_COMPILE"
    elif dstate == "EXPLORATION_COMPLETE":
        task_type = "OMEGA_MODEL_EXPLORATION"
        guidance_override = (
            "纯探索调研已收敛且无阻断项，无需编译实施计划；可直接交付调研报告，或补齐 model/delta.json 后运行 osmp model compile。"
        )
    elif dstate == "EXPLORATION_REQUIRED":
        task_type = "OMEGA_MODEL_EXPLORATION"
    elif dstate == "RESEARCH_IN_PROGRESS":
        task_type = "SUBAGENT_MODEL_RESEARCH"
    else:
        task_type = "HUMAN_OR_OMEGA_MODEL_DECISION"

    bq_list = derived.get("blocking_questions") or []
    merge_list = derived.get("pending_research_merges") or []
    indep_list = derived.get("independent_actions") or []
    conflicts = derived.get("conflicts") or []
    stale_confs = derived.get("stale_confirmations") or []
    challenged = derived.get("challenged_hypotheses") or []
    unverified_crit = derived.get("unverified_critical_hypotheses") or []

    state_header = (
        "STATE: EXPLORATION_COMPLETE"
        if dstate == "EXPLORATION_COMPLETE"
        else f"STATE: MODEL_DISCOVERY ({dstate})"
    )
    out_lines = [
        *_routing_header(state_header, task_type, guidance_override=guidance_override),
        f"CHANGE: {cdir.name}",
        *_publish_recovery_lines(repo, pub_state),
        f"READY_TO_COMPILE: {str(bool(derived.get('ready_to_compile'))).lower()}",
        f"BLOCKING_QUESTIONS: {len(bq_list)}",
    ]
    for bq in bq_list:
        out_lines.append(f"  - [{bq.get('tradeoff_id', '')}] {bq.get('title', '')}")
    out_lines.append(f"PENDING_RESEARCH_MERGES: {len(merge_list)}")
    for mg in merge_list:
        late_flag = "late=true" if mg.get("late_arrival") else "late=false"
        out_lines.append(f"  - [{mg.get('research_id', '')}] {mg.get('topic', '')} ({late_flag})")
    for action in derived.get("next_actions") or []:
        if action.get("blocking") and action["action"] in ("continue_research", "collect_or_terminate"):
            out_lines.append(f"BLOCKING_RESEARCH: {action['research_id']} {action['topic']} ({action['status']}) next={action['action']}")
    out_lines.append(f"INDEPENDENT_ACTIONS: {len(indep_list)}")
    for act in indep_list:
        ref_id = act.get("research_id") or act.get("task_id") or ""
        label = act.get("topic") or act.get("title") or ""
        out_lines.append(f"  - {act.get('action', '')}: {ref_id} {label}".rstrip())
    if conflicts:
        out_lines.append(f"MODEL_CONFLICTS: {len(conflicts)}")
        for cf in conflicts:
            out_lines.append(f"  - [{cf.get('code', '')}] {cf.get('object_id', '')}: {cf.get('detail', '')}")
    if challenged:
        out_lines.append(f"CHALLENGED_HYPOTHESES: {len(challenged)}")
        for ch in challenged:
            out_lines.append(
                f"  - [{ch.get('contribution_id', '')}] targets={','.join(ch.get('target_ids') or [])} "
                f"research={','.join(ch.get('challenge_research_ids') or [])}"
            )
    if unverified_crit:
        out_lines.append(f"UNVERIFIED_CRITICAL_HYPOTHESES: {len(unverified_crit)}")
        for uch in unverified_crit:
            out_lines.append(f"  - [{uch.get('contribution_id', '')}] targets={','.join(uch.get('target_ids') or [])}")
    if stale_confs:
        out_lines.append(f"STALE_CONFIRMATIONS: {len(stale_confs)}")
        for sc in stale_confs:
            out_lines.append(f"  - {sc.get('target_id', '')}: {sc.get('status', '')}")
    if dstate == "EXPLORATION_COMPLETE":
        out_lines.append("EXPLORATION_COMPLETE: true")
        out_lines.append(f"NEXT_OPTIONS: 交付调研报告归档，或补齐 model/delta.json 后运行 osmp model compile {cdir}")
    elif dstate == "TARGET_DELTA_REQUIRED":
        sel_cid = str(derived.get("selected_candidate") or "")
        out_lines.append("TARGET_DELTA_REQUIRED: true")
        if sel_cid:
            out_lines.append(f"SELECTED_CANDIDATE: {sel_cid}")
        out_lines.append(f"NEXT_ACTION: 请在 {cdir}/model/delta.json 或 model/candidates/ 补齐非空变更 delta 后运行 osmp model compile {cdir}")
    elif dstate == "EXPLORATION_REQUIRED":
        first_action = (derived.get("next_actions") or [{}])[0]
        if first_action.get("question"):
            out_lines.append(f"QUESTION: {first_action['question']}")
    out_lines.append("REVIEW_CMD: " + shlex.join([
        "bash", str(Path(SCRIPTS_DIR) / "validate.sh"), "osmp", "model", "review",
        str(cdir), "--root", str(repo), "--mode", "co_creation",
    ]))
    out_lines.append(f"SUMMARY: {derived.get('summary', '')}")
    return 0, lines, "\n".join(out_lines) + "\n"


def _cmd_step_v3(cdir: Path, repo: Path) -> tuple:
    """v3 六态与硬熔断纯函数步进渲染，返回 (rc, lines, rendered_output)。"""
    rc, v3_lines, meta = ephemeral_engine.derive_v3_step_state(str(cdir), repo_root=str(repo))
    validate_sh_abs = str((Path(SCRIPTS_DIR) / "validate.sh").resolve())
    abs_cdir = str(cdir.resolve())
    vq = shlex.quote(validate_sh_abs)
    cq = shlex.quote(abs_cdir)

    state = meta["state"]
    header = _routing_header(f"STATE: {state}", meta["next_task_type"])
    common_meta = [
        f"CHANGE: {meta['change']}",
        f"EPHEMERAL_ROOT: {meta['ephemeral_root']}",
        f"HARNESS_DIR: {meta['harness_dir']}",
    ]

    if state == "FUSE_HALTED":
        out_lines = [
            *header,
            *common_meta,
            f"HALTED_STAGE: {meta['halted_stage']}",
            f"CONSECUTIVE_FAILURES: {meta['consecutive_failures']}",
            f"MAX_RETRY: {meta.get('max_retry', ephemeral_engine.MAX_RETRY)}",
            f"RESET_CMD: bash {vq} osmp step {cq} --reset-fuse",
        ]
        out = _format_with_diagnosis(out_lines, v3_lines) if v3_lines else "\n".join(out_lines) + "\n"
        return rc, v3_lines, out

    common_meta.extend(_publish_recovery_lines(repo, meta))

    if state == "S0_NEED_PROBE":
        out_lines = [
            *header,
            *common_meta,
            f"HEAD_COMMIT: {meta['head_commit']}",
            "REQUIRED_HARNESS: probe_slice, probe_trace",
            f"NEXT: bash {vq} osmp probe {cq}",
        ]
        return rc, v3_lines, "\n".join(out_lines) + "\n"

    if state == "S1_DIFF_PLAN_AND_SIGN":
        substate = meta.get("substate", "")
        if substate == "PLAN_MISSING" and _has_collab_state(cdir):
            return _cmd_step_model_discovery(cdir, repo, pub_state=meta)
        if substate in ("PLAN_MISSING", "PLAN_PARSE_ERROR", "PLAN_INVALID"):
            if substate == "PLAN_MISSING" and not v3_lines:
                fail(
                    v3_lines,
                    f"osmp:未找到 plan.json 或 plan.yaml ({meta['rel_change_dir']})",
                    "osmp:计划缺失",
                )
            if v3_lines:
                _append_diagnostics_log(cdir, v3_lines)
            out = _format_with_diagnosis([*header, *common_meta, f"SUBSTATE: {substate}"], v3_lines)
            return 1, v3_lines, out

        _safe_render_html(cdir)
        sha = meta["semantic_sha256"]
        if substate == "FEEDBACK_PENDING":
            out_lines = [
                *header,
                *common_meta,
                "SUBSTATE: FEEDBACK_PENDING",
                f"PLAN_SEMANTIC_SHA256: {sha}",
                f"REVIEW_VIEW: {cdir / 'LOGICAL_PLAN.html'}",
                *_format_feedback_lines(meta.get("pending_feedback") or {}),
            ]
            return 0, v3_lines, "\n".join(out_lines) + "\n"
        ack_mask = "<在网页图上全选审阅单元解锁>"
        cmds = _resolved_cli_commands(cdir, sha, ack_mask)
        review_cmd = cmds["review_cmd"]
        sign_cmd_masked = cmds["sign_cmd"].replace(shlex.quote(ack_mask), ack_mask)
        plan_obj = None
        try:
            plan_obj = plan_ir.load_plan(str(cdir))
        except Exception:
            plan_obj = None
        collab_blockers = _format_model_collab_blockers(cdir, repo, plan=plan_obj)
        leaf_amend_hint: list[str] = []
        if substate == "DRIFTED":
            try:
                lock_info = logical_view.lock_status_of(cdir, plan=plan_obj)
                if lock_info.get("architecture_unchanged"):
                    leaf_amend_hint.append(f"LEAF_AMEND_HINT: bash {vq} osmp amend-leaves {cq}")
            except Exception:
                pass
        out_lines = [
            *header,
            *common_meta,
            f"SUBSTATE: {substate}",
            *([f"LOCKED_SHA256: {meta['locked_sha256']}"] if substate == "DRIFTED" and meta.get("locked_sha256") else []),
            f"PLAN_SEMANTIC_SHA256: {sha}",
            f"REVIEW_UNITS: {meta.get('review_units', 0)}",
            f"REVIEW_CHECKPOINTS: {meta.get('review_checkpoints', 0)}",
            f"REVIEW_VIEW: {cdir / 'LOGICAL_PLAN.html'}",
            f"REVIEW_SERVER_ACTION: {review_cmd}",
            f"OFFLINE_SIGN_FALLBACK: {sign_cmd_masked}",
            *leaf_amend_hint,
            *collab_blockers,
        ]
        if substate == "DRIFTED":
            locked_sha = meta.get("locked_sha256") or "<缺失>"
            fail(
                v3_lines,
                f"osmp:签字快照漂移 锁定={locked_sha[:12]} 当前={sha[:12]} (✗R29)",
                "osmp:签字快照漂移",
            )
            _append_diagnostics_log(cdir, v3_lines)
            return 1, v3_lines, _format_with_diagnosis(out_lines, v3_lines)
        return rc, v3_lines, "\n".join(out_lines) + "\n"

    if state == "S2_SANDBOX_EXEC":
        ready = meta.get("ready_work_orders") or []
        proven_leaves = meta.get("proven_leaves") or []
        remaining_leaves = meta.get("remaining_leaves") or []
        if len(ready) == 0 and remaining_leaves:
            v3_lines.append(
                f"FAIL osmp:就绪面死锁 尚有未完成叶 {', '.join(remaining_leaves)} 但无可执行就绪工单 (✗R02) [osmp:就绪面死锁]"
            )
            _append_diagnostics_log(cdir, v3_lines)
            deadlock_header = [
                *_routing_header("STATE: S2_SANDBOX_EXEC", "OMEGA_PLAN_REPAIR"),
                *common_meta,
                f"PROVEN_LEAVES: {', '.join(proven_leaves) if proven_leaves else 'none'}",
                f"REMAINING_LEAVES: {', '.join(remaining_leaves)}",
                "READY_WORK_ORDERS: 0",
            ]
            return 1, v3_lines, _format_with_diagnosis(deadlock_header, v3_lines)

        out_lines = [
            *header,
            *common_meta,
            f"BASE_COMMIT: {meta.get('base_commit', '')}",
            f"PROVEN_LEAVES: {', '.join(proven_leaves) if proven_leaves else 'none'}",
            f"REMAINING_LEAVES: {', '.join(remaining_leaves) if remaining_leaves else 'none'}",
            f"READY_WORK_ORDERS: {len(ready)}",
        ]
        for wo in ready:
            merged_str = str(bool(wo.get("merged", False))).lower()
            weight_val = wo.get("weight", 1.0)
            out_lines.append(
                f"WORK_ORDER: {wo['wo_id']} wave={wo.get('wave', 1)} merged={merged_str} weight={weight_val}"
            )
            out_lines.append(f"  LEAVES: {', '.join(wo['leaves'])}")
            out_lines.append(f"  TOUCHES: {', '.join(wo['touches'])}")
            out_lines.append(f"  HARNESS_VERIFY: {meta['harness_dir']}/wo_{wo['wo_id']}_verify")
            out_lines.append(f"  DONE_CMD: bash {vq} osmp done {cq} --order {shlex.quote(wo['wo_id'])}")
        reject_notes = meta.get("reject_notes") or []
        if reject_notes:
            out_lines.append(f"REJECT_NOTES_COUNT: {len(reject_notes)}")
            for entry in reject_notes:
                cid = entry.get("counterexample_id", "")
                wid = entry.get("wo_id") or "-"
                rsn = entry.get("reason") or ""
                out_lines.append(f"REJECT_NOTES [{cid}] wo={wid} reason={rsn}")
                for note in entry.get("notes") or []:
                    loc = f"{note.get('file', '')}:{note.get('line', '')}" if note.get("file") else "-"
                    nid = note.get("node_id") or "-"
                    quote = json.dumps(str(note.get("quote") or ""), ensure_ascii=False)
                    out_lines.append(f"  NOTE loc={loc} node={nid} quote={quote} body={note.get('body', '')}")
        return rc, v3_lines, "\n".join(out_lines) + "\n"

    if state == "S3_BLIND_ADVERSARY_SYNTH":
        bc_rc, bc_lines, _bc_payload = ephemeral_engine.export_blind_contract(cdir, repo_root=repo)
        bc_path = cdir / ".osmp" / "blind_contract.json"
        bc_hint = (
            f"BLIND_CONTRACT: {bc_path}"
            if bc_rc == 0
            else f"BLIND_CONTRACT_ERROR: {'; '.join(bc_lines) or 'export failed'}"
        )
        out_lines = [
            *header,
            *common_meta,
            f"TREE_BASE: {meta['tree_base']}",
            f"BLIND_WORKTREE_ROOT: {meta['tree_base']}",
            bc_hint,
            "BLIND_ENVELOPE: tree-base + .osmp/blind_contract.json + plan.json(contracts/ports/core_logic) + .osmp/probe.json(trace) [FORBID reading Tree_cand]",
            f"MUTATOR_TARGET: git diff {meta.get('base_commit', '')}..Tree_cand",
        ]
        hard_blocks = meta.get("hard_blocks") or []
        if hard_blocks:
            hb_summary = "; ".join(
                f"{hb.get('id', '?')}[{hb.get('code', '')}]: {hb.get('message', '')}"
                if isinstance(hb, dict) else str(hb)
                for hb in hard_blocks
            )
            out_lines.append(f"HARD_BLOCKS: {hb_summary}")
        missing_pv = meta.get("missing_proven_verifiers") or []
        if missing_pv:
            preview = ", ".join(missing_pv[:8]) + (f" (+{len(missing_pv) - 8} more)" if len(missing_pv) > 8 else "")
            out_lines.append(
                f"MISSING_PROVEN_VERIFIERS: count={len(missing_pv)} orders=[{preview}] "
                "(synth will mount read-only fallback package tests for touched files unless OSMP_SYNTH_FALLBACK_PKG_TEST=0)"
            )
        ckpt_summary = ephemeral_engine.load_synth_checkpoint_summary(cdir, repo_root=repo)
        mutant_count = 0
        if ckpt_summary is not None and int(ckpt_summary.get("total_mutants") or 0) > 0:
            mutant_count = int(ckpt_summary["total_mutants"])
        else:
            manifest_path = Path(meta["ephemeral_root"]) / "mutants" / "manifest.json"
            if manifest_path.is_file():
                try:
                    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
                    if isinstance(manifest_data, dict) and isinstance(manifest_data.get("mutants"), list):
                        mutant_count = max(1, len(manifest_data["mutants"]))
                    elif isinstance(manifest_data, list):
                        mutant_count = max(1, len(manifest_data))
                except (OSError, ValueError):
                    pass
        if mutant_count <= 0:
            est_hunks = ephemeral_engine.estimate_substantive_hunk_count(
                repo,
                str(meta.get("base_commit") or ""),
                rel_cdir=str(meta.get("rel_change_dir") or ""),
            )
            mutant_count = max(1, est_hunks) if est_hunks > 0 else 1

        host_res = ephemeral_engine._sample_host_resources(eph_root=Path(meta["ephemeral_root"]))
        pinned_workers = ephemeral_engine._parse_pinned_synth_workers(mutant_count)
        init_workers = ephemeral_engine._resolve_synth_workers(mutant_count, resources=host_res)
        verify_elapsed = 0.0
        proven_count = 0
        for receipt in sorted((cdir / ".osmp" / "proven").glob("*.json")):
            try:
                verify_elapsed += float(json.loads(receipt.read_text(encoding="utf-8")).get("verify_elapsed_sec", 0.0))
                proven_count += 1
            except (OSError, ValueError, TypeError):
                continue

        if ckpt_summary is not None and int(ckpt_summary.get("completed") or 0) > 0:
            tel = ckpt_summary.get("telemetry") or {}
            completed = int(ckpt_summary["completed"])
            total = int(ckpt_summary["total_mutants"])
            remaining = int(ckpt_summary["remaining"])
            est_remaining_sec = ephemeral_engine._estimate_remaining_synth_sec(
                remaining,
                tel,
                base_suite_elapsed_sec=float(ckpt_summary.get("base_suite_elapsed_sec") or 0.0),
            )
            resume_args, timeout_ms, cost_lines = ephemeral_engine._synth_resume_advice(
                est_remaining_sec, tel, float(ckpt_summary.get("base_suite_elapsed_sec") or 0),
                ckpt_summary.get("script_baseline_sec") or {},
            )
            out_lines.extend(cost_lines)
            obs_w = int(tel.get("observed_workers") or init_workers)
            worker_desc = (
                f"pinned ({pinned_workers})"
                if pinned_workers is not None
                else f"auto (adaptive<=80%, pow2, observed={obs_w}, cpu={host_res['cpu_count']})"
            )
            out_lines.append(
                f"SYNTH_CHECKPOINT: completed={completed}/{total} remaining={remaining} "
                f"killed={ckpt_summary['killed']} survived={ckpt_summary['survived']} "
                + ("(reuse subject to calibration)" if ckpt_summary.get("fallback_bound") else "(historical timing only)")
            )
            out_lines.append(
                f"SYNTH_CALIBRATION: wall_sec_per_mutant={float(tel.get('wall_sec_per_mutant') or 0.0):.2f} "
                f"core_sec_mean={float(tel.get('mean_core_sec') or 0.0):.2f} "
                f"core_sec_p50={float(tel.get('p50_core_sec') or 0.0):.2f} "
                f"core_sec_p90={float(tel.get('p90_core_sec') or 0.0):.2f} "
                f"est_remaining_sec={int(round(est_remaining_sec))}"
            )
            out_lines.append(
                f"EXEC_HINT: background=true, timeout_ms={timeout_ms}, env=PYTHONUNBUFFERED=1, OSMP_SYNTH_WORKERS={worker_desc}"
            )
            out_lines.append(
                "EXEC_NOTE: timeout_ms is empirically calibrated from pilot/checkpoint telemetry with no artificial cap; "
                "completed mutants are checkpointed incrementally (optional: pass --time-budget <sec> for bounded resumable slices)"
            )
            out_lines.append(f"NEXT: bash {vq} osmp synth {cq}{resume_args}")
        elif mutant_count > ephemeral_engine.DEFAULT_SYNTH_PILOT_THRESHOLD:
            pilot_n = min(mutant_count, ephemeral_engine.DEFAULT_SYNTH_PILOT_SIZE)
            avg_wo = (verify_elapsed / float(proven_count)) if proven_count > 0 else 5.0
            pilot_est_sec = 90.0 + verify_elapsed * 2.0 + float(pilot_n) * max(15.0, avg_wo * 3.0) / float(max(1, init_workers))
            pilot_timeout_ms = ephemeral_engine._recommended_watchdog_timeout_ms(
                pilot_est_sec,
                safety_factor=2.0,
                floor_sec=600.0,
            )
            worker_desc = (
                f"pinned ({pinned_workers})"
                if pinned_workers is not None
                else f"auto (adaptive<=80%, pow2, init={init_workers}, cpu={host_res['cpu_count']})"
            )
            out_lines.append(
                f"SYNTH_CALIBRATION: UNCALIBRATED (estimated_mutants={mutant_count} > {ephemeral_engine.DEFAULT_SYNTH_PILOT_THRESHOLD}; "
                "run --pilot first for empirical timing, results are checkpointed and reused)"
            )
            out_lines.append(
                f"EXEC_HINT: background=true, timeout_ms={pilot_timeout_ms}, env=PYTHONUNBUFFERED=1, OSMP_SYNTH_WORKERS={worker_desc}"
            )
            out_lines.append(
                f"EXEC_NOTE: pilot runs {pilot_n} stratified mutants plus all pre-checks and persists them to the reusable checkpoint; "
                "rerun osmp step afterward for an empirically calibrated full-run EXEC_HINT (OSMP_SYNTH_WORKERS adapts automatically to live host resources)"
            )
            out_lines.append(f"PREFLIGHT_CMD: bash {vq} osmp check-harness {cq}")
            out_lines.append(f"NEXT: bash {vq} osmp synth {cq} --pilot")
            out_lines.append(f"FULL_SYNTH_CMD: bash {vq} osmp synth {cq}")
        else:
            avg_wo = (verify_elapsed / float(proven_count)) if proven_count > 0 else 5.0
            estimated_sec = 60.0 + verify_elapsed + float(mutant_count) * max(5.0, avg_wo * 2.0) / float(max(1, init_workers))
            timeout_ms = ephemeral_engine._recommended_watchdog_timeout_ms(
                estimated_sec,
                safety_factor=2.5,
                floor_sec=600.0,
            )
            worker_desc = (
                f"pinned ({pinned_workers})"
                if pinned_workers is not None
                else f"auto (adaptive<=80%, pow2, init={init_workers}, cpu={host_res['cpu_count']})"
            )
            out_lines.append(
                f"EXEC_HINT: background=true, timeout_ms={timeout_ms}, env=PYTHONUNBUFFERED=1, OSMP_SYNTH_WORKERS={worker_desc}"
            )
            out_lines.append(
                "EXEC_NOTE: timeout_ms is a caller-side watchdog with no artificial cap; "
                "OSMP_SYNTH_WORKERS adapts automatically to live host CPU/memory/throughput and progress is checkpointed incrementally"
            )
            out_lines.append(f"PREFLIGHT_CMD: bash {vq} osmp check-harness {cq}")
            out_lines.append(f"NEXT: bash {vq} osmp synth {cq}")
        return rc, v3_lines, "\n".join(out_lines) + "\n"

    if state == "S4_COUNTEREXAMPLE_RULING":
        _safe_render_html(cdir)
        if meta.get("next_task_type") == "SUBAGENT_COUNTEREXAMPLE_REPAIR":
            repair_items = meta.get("counterexamples") or []
            repair_summary = ", ".join(
                f"{item.get('id', '?')}:{item.get('kind', '?')}@{item.get('file', '?')}:{item.get('line', 1)}"
                for item in repair_items[:8]
            )
            out_lines = [
                *header,
                *common_meta,
                f"SUBSTATE: {meta.get('substate', 'AGENT_REPAIR_REQUIRED')}",
                f"COUNTEREXAMPLES_COUNT: {meta.get('counterexamples_count', 0)}",
                f"REPAIR_ITEMS: {repair_summary or 'none'}",
                f"NEXT: 重开对应叶工单修复代码后运行 bash {vq} osmp done {cq} --order <WORK_ORDER> 与 bash {vq} osmp synth {cq}",
            ]
            if meta.get("rulings_error") and (cdir / ".osmp" / "rulings.json").is_file():
                out_lines.append(f"RULINGS_STATUS: {meta['rulings_error']}")
            return rc, v3_lines, "\n".join(out_lines) + "\n"
        out_lines = [
            *header,
            *common_meta,
            f"COUNTEREXAMPLES_COUNT: {meta.get('counterexamples_count', 0)}",
            f"REVIEW_VIEW: {cdir / 'LOGICAL_PLAN.html'}",
            f"REVIEW_SERVER_ACTION: bash {vq} osmp review {cq}",
            f"CLI_RULE_FALLBACK: bash {vq} osmp rule {cq} --rulings-json '<json>'",
        ]
        if meta.get("rulings_error"):
            out_lines.append(f"RULINGS_STATUS: {meta['rulings_error']}")
        return rc, v3_lines, "\n".join(out_lines) + "\n"

    if state == "S5_READY_TO_FOLD":
        if not meta.get("laws_ready"):
            unmet = meta.get("unmet_laws") or []
            out_lines = [
                *header,
                *common_meta,
                f"SUBSTATE: {meta.get('substate', 'LAW_INTERNALIZE_PENDING')}",
                "LAWS_READY: false",
                f"UNMET_LAWS: {'; '.join(str(item) for item in unmet) if unmet else 'none'}",
                f"NEXT: bash {vq} osmp step {cq}",
            ]
            return rc, v3_lines, "\n".join(out_lines) + "\n"

        out_lines = [
            *header,
            *common_meta,
            f"SUBSTATE: {meta.get('substate', 'READY')}",
            "LAWS_READY: true",
            "FOLD_BRIEF_REQUIRED: before fold, Ω must present a plain-language change brief for human review (费曼式: 原问题、目标工作方式、改了什么、凭什么可用、剩余风险与边界)",
            "FOLD_BRIEF_INPUT: plan.json why/adrs/contracts/domains + .osmp/counterexamples.json calibration + verified receipts; do not substitute gate counts for the explanation",
            f"FOLD_CMD: bash {vq} osmp fold {cq}",
        ]
        return rc, v3_lines, "\n".join(out_lines) + "\n"

    out_lines = [*header, *common_meta]
    return rc, v3_lines, "\n".join(out_lines) + "\n"


def cmd_step(change_dir, repo_root=None, force_v3: bool = False) -> tuple:
    """单按钮纯函数状态推导与动作投喂，返回 (rc, lines, rendered_output)。"""
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rel_cdir = _rel_change(cdir, repo)
    lines = []

    if _is_v3_change(cdir, force_v3=force_v3):
        return _cmd_step_v3(cdir, repo)

    has_collab = _has_collab_state(cdir)
    pub_state = ephemeral_engine.model_fold.inspect_publish_state(repo) if has_collab else None
    if has_collab:
        halted_stage, fail_cnt = ephemeral_engine.consecutive_failures(cdir)
        if halted_stage is not None:
            validate_sh_abs = str((Path(SCRIPTS_DIR) / "validate.sh").resolve())
            vq = shlex.quote(validate_sh_abs)
            cq = shlex.quote(str(cdir.resolve()))
            out_lines = [
                *_routing_header("STATE: FUSE_HALTED", "HUMAN_FUSE_INTERVENTION"),
                f"CHANGE: {cdir.name}",
                f"HALTED_STAGE: {halted_stage}",
                f"CONSECUTIVE_FAILURES: {fail_cnt}",
                f"MAX_RETRY: {ephemeral_engine.MAX_RETRY}",
                f"RESET_CMD: bash {vq} osmp step {cq} --reset-fuse",
            ]
            return 1, lines, "\n".join(out_lines) + "\n"

    if not (cdir / "plan.json").is_file() and not (cdir / "plan.yaml").is_file():
        if has_collab:
            return _cmd_step_model_discovery(cdir, repo, pub_state=pub_state)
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

    if lock_info["status"] in ("UNSIGNED", "DRIFTED"):
        pending_fb = active_feedback_of(cdir, sha)
        if pending_fb is not None:
            if lock_info["status"] == "UNSIGNED":
                plan_compile.compile_change(str(cdir), repo_root=str(repo))
            _safe_render_html(cdir)
            ok(lines, f"osmp:当前快照存在 {len(pending_fb['items'])} 条未决人类批注，路由 Ω 修订 plan.json", "osmp:批注待修订")
            out = "\n".join([
                *_routing_header("STATE: S5_HUMAN_CHECKPOINT (FEEDBACK_PENDING)", "OMEGA_PLAN_REPAIR"),
                f"CHANGE: {plan['change']}",
                "SUBSTATE: FEEDBACK_PENDING",
                f"SEMANTIC_SHA256: {sha}",
                f"LOGICAL_PLAN_HTML: {rel_cdir}/LOGICAL_PLAN.html",
                *_format_feedback_lines(pending_fb),
            ]) + "\n"
            return 0, lines, out

    if lock_info["status"] == "UNSIGNED":
        plan_compile.compile_change(str(cdir), repo_root=str(repo))
        logical_view.render_html(str(cdir))
        checkpoints = plan_ir.derive_review_checkpoints(plan)
        units = plan_ir.derive_review_units(plan)
        ack_mask = "<在网页图上全选审阅单元解锁>"
        cmds = _resolved_cli_commands(cdir, sha, ack_mask)
        review_cmd = cmds["review_cmd"]
        sign_cmd_masked = cmds["sign_cmd"].replace(shlex.quote(ack_mask), ack_mask)
        ok(lines, "osmp:等待人类在 LOGICAL_PLAN.html 逐项勾选审阅焦点并签字", "osmp:待签字检查点")
        extra_lines = [*(_publish_recovery_lines(repo, pub_state) if has_collab else []), *_format_model_collab_blockers(cdir, repo, plan=plan)]
        out = "\n".join([
            *_routing_header("STATE: S5_HUMAN_CHECKPOINT (UNSIGNED)", "HUMAN_SIGN_CHECKPOINT"),
            f"CHANGE: {plan['change']}",
            f"SEMANTIC_SHA256: {sha}",
            f"REVIEW_CHECKPOINTS: {len(checkpoints)}",
            f"REVIEW_UNITS: {len(units)}",
            f"LOGICAL_PLAN_HTML: {rel_cdir}/LOGICAL_PLAN.html",
            f"REVIEW_SERVER_CMD: {review_cmd}",
            *extra_lines,
            f"ACTION_REQUIRED: 请启动本地审阅服务在图上勾选全部 {len(units)} 个决策单元（覆盖 {len(checkpoints)} 项审阅焦点）后一键直签，或执行绝对路径静态签字命令：",
            f"  {review_cmd}",
            f"  {sign_cmd_masked}",
        ]) + "\n"
        return 0, lines, out

    if lock_info["status"] == "DRIFTED":
        logical_view.render_html(str(cdir))
        checkpoints = plan_ir.derive_review_checkpoints(plan)
        units = plan_ir.derive_review_units(plan)
        ack_mask = "<在网页图上全选审阅单元解锁>"
        cmds = _resolved_cli_commands(cdir, sha, ack_mask)
        review_cmd = cmds["review_cmd"]
        sign_cmd_masked = cmds["sign_cmd"].replace(shlex.quote(ack_mask), ack_mask)
        locked_ack = lock_info.get("locked_ack_digest") or "<缺失>"
        fail(
            lines,
            f"osmp:签字快照漂移 锁定={lock_info['locked_sha256'][:12]} 当前={sha[:12]} ack={locked_ack[:8]} (✗R29)",
            "osmp:签字快照漂移",
        )
        _append_diagnostics_log(cdir, lines)
        extra_lines = [*(_publish_recovery_lines(repo, pub_state) if has_collab else []), *_format_model_collab_blockers(cdir, repo, plan=plan)]
        header = [
            *_routing_header("STATE: S5_HUMAN_CHECKPOINT (DRIFTED)", "HUMAN_DRIFT_RULING"),
            f"CHANGE: {plan['change']}",
            f"LOCKED_SHA256: {lock_info['locked_sha256']}",
            f"CURRENT_SHA256: {sha}",
            f"REVIEW_CHECKPOINTS: {len(checkpoints)}",
            f"REVIEW_UNITS: {len(units)}",
            f"LOGICAL_PLAN_HTML: {rel_cdir}/LOGICAL_PLAN.html",
            f"REVIEW_SERVER_CMD: {review_cmd}",
            *extra_lines,
            f"RECOVER_OR_RESIGN: 请启动本地审阅服务重新在图上勾选全部 {len(units)} 个决策单元（覆盖 {len(checkpoints)} 项审阅焦点）一键重签，或执行绝对路径静态重签命令：",
            f"  {review_cmd}",
            f"  {sign_cmd_masked}",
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

    pending_fb = active_feedback_of(cdir, actual_sha)
    if pending_fb is not None:
        if fail(
            lines,
            f"osmp:存在未决批注 当前计划快照（{actual_sha[:12]}）仍有 {len(pending_fb['items'])} 条人类原位批注待修订，拒绝签字放行 (✗R42)",
            "osmp:存在未决批注",
        ) != 0:
            return 1, lines

    model_issues = _check_plan_model_sign_readiness(cdir, repo, plan)
    if model_issues:
        for issue_code, issue_msg in model_issues:
            tag = issue_code if issue_code in ("osmp:模型协作未就绪", "osmp:模型绑定漂移") else "osmp:模型协作未就绪"
            lines.append(f"FAIL {issue_msg} [{tag}]")
        return 1, lines

    if plan_ir.is_v3_plan(plan):
        rc, sign_lines = ephemeral_engine.sign_v3(str(cdir), given_sha, given_ack, repo_root=str(repo))
        if rc == 0:
            _safe_render_html(cdir)
        return rc, sign_lines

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

    sym_file = _locate_symptom_test_file(anchor["command"], repo, anchor["test_cases"])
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


class _ReviewHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _validate_review_token(headers, payload: dict, token: str) -> bool:
    header_tok = headers.get("X-OSMP-Token")
    has_body_tok = "token" in payload
    body_tok = payload.get("token") if has_body_tok else None
    if header_tok is not None and has_body_tok:
        return (
            isinstance(header_tok, str)
            and isinstance(body_tok, str)
            and bool(header_tok)
            and bool(body_tok)
            and secrets.compare_digest(header_tok, token)
            and secrets.compare_digest(body_tok, token)
        )
    if header_tok is not None:
        return (
            isinstance(header_tok, str)
            and bool(header_tok)
            and secrets.compare_digest(header_tok, token)
        )
    if has_body_tok:
        return (
            isinstance(body_tok, str)
            and bool(body_tok)
            and secrets.compare_digest(body_tok, token)
        )
    return False


def _load_or_init_collab(
    cdir: Path,
    repo: Path,
    *,
    mode: str = "single_request",
    contributor: str = "user",
) -> tuple[dict, dict, bool]:
    base_model = discovery_engine.load_model(repo, allow_empty=True, validate=False)
    if _has_collab_state(cdir):
        return base_model, discovery_engine.load_collaboration_state(cdir), False
    plan_obj = None
    if (cdir / "plan.json").is_file() or (cdir / "plan.yaml").is_file():
        try:
            plan_obj = plan_ir.load_plan(str(cdir))
        except Exception:
            plan_obj = None
    state = discovery_engine.init_collaboration(
        base_model,
        change=cdir.name,
        mode=mode,
        contributor=contributor,
        plan=plan_obj,
    )
    return base_model, state, True


def _compute_model_object_hashes(by_id: dict[str, dict]) -> dict[str, str]:
    return {oid: discovery_engine.compute_content_sha256(obj) for oid, obj in by_id.items()}


def _resolve_model_feedback_context(repo: Path, cdir: Path | None) -> tuple[dict | None, str, dict[str, str] | None, set[str] | None]:
    manifest_path = repo / discovery_engine.MODEL_DIR_REL / "manifest.json"
    if manifest_path.is_file():
        base_model = discovery_engine.load_model(repo, allow_empty=False, validate=False)
        rev = discovery_engine.compute_model_revision(base_model)
        idx = discovery_engine.index_model(base_model)
        by_id = idx["by_id"]
        return base_model, rev, _compute_model_object_hashes(by_id), set(by_id.keys())

    if cdir is not None and ((cdir / "plan.json").is_file() or (cdir / "plan.yaml").is_file()):
        plan = plan_ir.load_plan(str(cdir))
        binding = plan_ir.plan_model_binding_of(plan) if hasattr(plan_ir, "plan_model_binding_of") else None
        if isinstance(binding, dict) and str(binding.get("base_revision") or "").strip():
            rev = str(binding["base_revision"]).strip()
        else:
            rev = plan_ir.semantic_hash(plan)
        return None, rev, None, None

    empty = discovery_engine.load_model(repo, allow_empty=True, validate=False)
    return empty, discovery_engine.compute_model_revision(empty), {}, None


def _handle_model_feedback_request(
    repo: Path,
    feedback_dir: Path,
    payload: dict,
) -> tuple[int, dict]:
    try:
        base_model, current_rev, obj_hashes, valid_ids = _resolve_model_feedback_context(repo, feedback_dir)
    except Exception as exc:
        return 400, {"ok": False, "code": "MODEL_LOAD_FAILED", "error": str(exc)}

    reviewed_model = base_model
    req_action = str(payload.get("action") or "").strip()
    is_decision_action = req_action in ("select_candidate", "resolve_tradeoff")
    mode = payload.get("mode")
    expected_target = str(payload.get("target_revision") or "")
    if base_model is not None and (mode in ("change_review", "co_creation") or expected_target):
        candidate = str(payload.get("review_candidate_id") or "").strip() or None
        collab_for_cand = discovery_engine.load_collaboration_state(feedback_dir) if _has_collab_state(feedback_dir) else None
        if is_decision_action:
            try:
                delta, _ = _resolve_change_candidate_delta(
                    base_model, feedback_dir, root=repo, candidate_id=candidate, collab_state=collab_for_cand,
                )
                if delta is not None:
                    reviewed_model = discovery_engine.create_candidate(
                        base_model, delta, root=repo, candidate_id=candidate, validate=False,
                    )["model"]
            except (OSError, ValueError, KeyError):
                reviewed_model = base_model
        else:
            try:
                delta, _ = _resolve_change_candidate_delta(
                    base_model, feedback_dir, root=repo, candidate_id=candidate, collab_state=collab_for_cand,
                )
                if delta is not None:
                    reviewed_model = discovery_engine.create_candidate(
                        base_model, delta, root=repo, candidate_id=candidate, validate=False,
                    )["model"]
                if expected_target and (delta is None or discovery_engine.compute_model_revision(reviewed_model) != expected_target):
                    return 409, {"ok": False, "code": "STALE_REVISION", "error": "候选方案已变化，请刷新页面后重新核对。"}
            except (OSError, ValueError, KeyError) as exc:
                return 409, {"ok": False, "code": "STALE_REVISION", "error": f"无法核对候选方案：{exc}"}
    reviewed_objects = discovery_engine.index_model(reviewed_model)["by_id"] if reviewed_model is not None else {}
    if reviewed_model is not base_model:
        valid_ids = set(reviewed_objects)
        obj_hashes = _compute_model_object_hashes(reviewed_objects)
    valid_ok, http_status, msg, normalized = logical_view.validate_model_feedback_payload(
        payload,
        current_revision=current_rev,
        current_object_hashes=obj_hashes,
        valid_object_ids=valid_ids,
    )
    if not valid_ok:
        code = msg.split(":", 1)[0].strip() if ":" in msg else "INVALID_PAYLOAD"
        return http_status, {
            "ok": False,
            "code": code,
            "error": msg,
            **normalized,
        }

    if base_model is not None and feedback_dir == repo / "openspec" / ".generated" / "project-review":
        state = discovery_engine.load_collaboration_state(feedback_dir) if _has_collab_state(feedback_dir) else {}
        if state.get("base_revision") != current_rev:
            feedback_dir = feedback_dir / current_rev

    if not _has_collab_state(feedback_dir):
        model_for_init = base_model if base_model is not None else discovery_engine.load_model(repo, allow_empty=True, validate=False)
        init_mode = str(normalized.get("mode") or "single_request")
        if init_mode not in discovery_engine.ENTRY_MODES:
            init_mode = "single_request"
        init_state = discovery_engine.init_collaboration(
            model_for_init,
            change=feedback_dir.name,
            mode=init_mode,
            contributor=normalized["contributor"],
        )
        # 仅当 plan fallback 修订与空模型修订不同时对齐当前基线修订
        init_state["base_revision"] = current_rev
        discovery_engine.save_collaboration_state(feedback_dir, init_state)

    ext_payload = {
        k: v
        for k, v in payload.items()
        if k not in ("token", "action", "object_id", "base_revision", "raw_quote", "contributor")
    }
    for opt_k, opt_v in normalized.items():
        if opt_k not in ("action", "object_id", "base_revision", "raw_quote", "contributor"):
            ext_payload[opt_k] = opt_v

    ext_payload.pop("current_content", None)
    if normalized["object_id"] in reviewed_objects:
        current = reviewed_objects[normalized["object_id"]]
        if normalized["action"] == "confirm_target":
            ext_payload["content"] = current
        ext_payload["current_content"] = current
    try:
        receipt = discovery_engine.record_review_feedback(
            feedback_dir,
            object_id=normalized["object_id"],
            base_revision=normalized["base_revision"],
            action=normalized["action"],
            raw_quote=normalized["raw_quote"],
            contributor=normalized["contributor"],
            payload=ext_payload,
        )
    except discovery_engine.StaleBaseRevisionError as exc:
        err_code = "STALE_OBJECT_VERSION" if "object version" in str(exc).lower() else "STALE_REVISION"
        return 409, {"ok": False, "code": err_code, "error": str(exc)}
    except discovery_engine.QuestionCannotConfirmError as exc:
        return 400, {"ok": False, "code": exc.code, "error": str(exc)}
    except discovery_engine.CollaborationError as exc:
        return 400, {"ok": False, "code": exc.code, "error": str(exc)}

    return 200, {
        "ok": True,
        "status": "MODEL_FEEDBACK_RECORDED",
        "revision": current_rev,
        "feedback": receipt["feedback"],
        "action_result": receipt["action_result"],
        "state_paths": receipt["state_paths"],
    }


def _resolve_change_candidate_delta(
    base_model: dict,
    cdir: Path,
    *,
    root: Path,
    candidate_id: str | None = None,
    collab_state: dict | None = None,
) -> tuple[dict | None, str]:
    if candidate_id is not None:
        try:
            return discovery_engine.load_delta(cdir, candidate_id=candidate_id), f"candidate:{candidate_id}"
        except FileNotFoundError:
            eff_cands, _src_conflicts = discovery_engine.load_effective_candidates(cdir, collab_state)
            alt_entry = eff_cands.get(candidate_id)
            alt_delta = _extract_delta_dict(alt_entry)
            if alt_delta is not None:
                return alt_delta, f"effective_candidate:{candidate_id}"
            raise
    delta_file = cdir / discovery_engine.CHANGE_MODEL_DIR_REL / discovery_engine.DELTA_FILENAME
    if delta_file.is_file():
        return discovery_engine.load_delta(cdir), "delta.json"
    if (cdir / "plan.json").is_file() or (cdir / "plan.yaml").is_file():
        plan = plan_ir.load_plan(str(cdir))
        return discovery_engine.delta_from_plan(base_model, plan, root=root), "plan.json"
    return None, ""


def _find_balanced_details_span(html_text: str, marker: str) -> tuple[int, int] | None:
    start = html_text.find(marker)
    if start < 0:
        return None
    depth = 0
    for match in re.finditer(r"</?details\b[^>]*>", html_text[start:]):
        if match.group(0).startswith("</"):
            depth -= 1
            if depth == 0:
                return start, start + match.end()
        else:
            depth += 1
    return None


def _sync_model_view_candidate_readiness(
    html_path: Path,
    base_model: dict,
    collab_state: dict,
    *,
    cdir: Path,
    root: Path,
    mode: str,
    candidate_id: str | None,
) -> None:
    """用 evaluate_change_readiness 同步审阅页状态胶囊与抽屉，不篡改真实 selected_candidate。"""
    req_cand = candidate_id.strip() if isinstance(candidate_id, str) and candidate_id.strip() else None
    readiness = discovery_engine.evaluate_change_readiness(
        base_model,
        collab_state,
        change_dir=cdir,
        root=root,
        candidate_id=req_cand,
        fuse_halted=False,
    )
    html_text = html_path.read_text(encoding="utf-8")
    updated = html_text
    state_code = str(readiness.get("state") or "")
    st_label, st_guide = logical_view._MODEL_STATE_META.get(state_code, (state_code, ""))

    bar_start = updated.find('<div id="osmp-model-bar"')
    bar_end = updated.find('<div id="osmp-stale-banner"', bar_start) if bar_start >= 0 else -1
    if bar_start >= 0 and bar_end > bar_start:
        bar_slice = updated[bar_start:bar_end]
        if state_code:
            pill_html = (
                f'<span id="osmp-model-state-pill" class="osmp-wb-badge osmp-wb-state-{logical_view._esc(state_code)}" '
                f'data-state="{logical_view._esc(state_code)}" title="{logical_view._esc(st_guide)}">'
                f'{logical_view._esc(st_label)} ({logical_view._esc(state_code)})</span>'
            )
            pill_pat = re.compile(r'<span id="osmp-model-state-pill"[^>]*>.*?</span>', re.DOTALL)
            if pill_pat.search(bar_slice):
                bar_slice = pill_pat.sub(lambda _m: pill_html, bar_slice, count=1)

        stale_cnt = len(readiness.get("stale_confirmations") or [])
        stale_pat = re.compile(r'<span class="osmp-wb-badge osmp-wb-warn">过期确认 \d+</span>')
        if stale_cnt > 0:
            stale_badge = f'<span class="osmp-wb-badge osmp-wb-warn">过期确认 {stale_cnt}</span>'
            if stale_pat.search(bar_slice):
                bar_slice = stale_pat.sub(lambda _m: stale_badge, bar_slice, count=1)
            elif '<span id="osmp-model-diff-summary"' in bar_slice:
                bar_slice = bar_slice.replace('<span id="osmp-model-diff-summary"', stale_badge + '<span id="osmp-model-diff-summary"', 1)
            elif '<span id="osmp-model-ev-summary"' in bar_slice:
                bar_slice = bar_slice.replace('<span id="osmp-model-ev-summary"', stale_badge + '<span id="osmp-model-ev-summary"', 1)
        else:
            bar_slice = stale_pat.sub("", bar_slice, count=1)
        updated = updated[:bar_start] + bar_slice + updated[bar_end:]

    objects: dict = {}
    data_match = re.search(
        r'<script type="application/json" id="osmp-model-projection-data">(.*?)</script>',
        updated,
        re.DOTALL,
    )
    if data_match:
        try:
            embed_obj = json.loads(data_match.group(1))
            nav_obj = embed_obj.get("navigation") if isinstance(embed_obj, dict) else None
            if isinstance(nav_obj, dict) and isinstance(nav_obj.get("objects"), dict):
                objects = nav_obj["objects"]
        except ValueError:
            objects = {}
    dr_obj = readiness.get("drift_report") if isinstance(readiness.get("drift_report"), dict) else {}
    proj_for_sync = {
        "collaboration": collab_state,
        "discovery": readiness,
        "drift_report": dr_obj,
        "drift_findings": dr_obj.get("findings") or [],
        "blocking_findings": dr_obj.get("blocking_findings") or [],
        "background_findings": dr_obj.get("background_findings") or [],
    }
    disc_html = logical_view._render_discovery_summary(
        proj_for_sync,
        objects,
        active_candidate_id=req_cand or "",
        mode=mode,
    )
    disc_span = _find_balanced_details_span(updated, '<details id="osmp-discovery" class="osmp-wb-drawer">')
    if disc_span is not None and disc_html:
        updated = updated[:disc_span[0]] + disc_html + updated[disc_span[1]:]

    if updated != html_text:
        tmp_path = html_path.parent / f".{html_path.name}.tmp.{os.getpid()}.{threading.get_ident()}"
        tmp_path.write_text(updated, encoding="utf-8")
        os.replace(tmp_path, html_path)


def _render_model_view_file(
    base_model: dict,
    *,
    root: Path,
    out_path: Path,
    mode: str,
    cdir: Path | None = None,
    candidate_id: str | None = None,
    focus_id: str | None = None,
    require_delta: bool = False,
) -> tuple[int, list[str], str, dict | None]:
    target_model = None
    delta_obj = None
    collab_state = None
    candidates_map = None
    eff_cands: dict[str, dict] = {}
    pkg = None

    if cdir is not None:
        if _has_collab_state(cdir):
            collab_state = discovery_engine.load_collaboration_state(cdir)
        eff_cands, _src_conflicts = discovery_engine.load_effective_candidates(cdir, collab_state)
        if eff_cands:
            candidates_map = {}
            for cid, d_raw in eff_cands.items():
                cand_delta = _extract_delta_dict(d_raw)
                if cand_delta is None:
                    continue
                try:
                    candidates_map[cid] = discovery_engine.create_candidate(
                        base_model,
                        cand_delta,
                        candidate_id=cid,
                        root=root,
                        strict_base_revision=False,
                        validate=False,
                    )
                except Exception:
                    continue
        if mode in ("change_review", "co_creation") or candidate_id is not None or require_delta:
            try:
                delta_obj, _src = _resolve_change_candidate_delta(
                    base_model, cdir, root=root, candidate_id=candidate_id, collab_state=collab_state,
                )
            except Exception:
                if require_delta or candidate_id is not None:
                    raise
                delta_obj = None
            if delta_obj is not None:
                eff_cid = candidate_id or str(delta_obj.get("candidate_id") or "") or None
                pkg = discovery_engine.create_candidate(
                    base_model,
                    delta_obj,
                    candidate_id=eff_cid,
                    root=root,
                    strict_base_revision=False,
                    validate=False,
                )
                target_model = pkg["model"]
                if candidates_map is None:
                    candidates_map = {pkg["candidate_id"]: pkg}
                else:
                    candidates_map[pkg["candidate_id"]] = pkg
            elif require_delta:
                raise FileNotFoundError(f"未在 {cdir} 找到候选 delta 或 plan.json")

    if cdir is None:
        review_dir = root / "openspec" / ".generated" / "project-review"
        revision = discovery_engine.compute_model_revision(base_model)
        for folder in (review_dir / revision, review_dir):
            if _has_collab_state(folder):
                state = discovery_engine.load_collaboration_state(folder)
                if state.get("base_revision") == revision:
                    collab_state = state
                    break
    if delta_obj is not None:
        impact_ids = discovery_engine.extract_delta_target_ids(base_model, delta_obj)
        drift_report = discovery_engine.detect_drift(
            base_model, root, impact_object_ids=impact_ids, delta=delta_obj,
        )
    else:
        drift_report = discovery_engine.detect_drift(base_model, root)
    rc, lines, rendered_path = logical_view.render_model_html(
        base_model,
        change_dir=cdir,
        candidate_id=candidate_id,
        output_path=out_path,
        mode=mode,
        target_model=target_model,
        delta=delta_obj,
        collab_state=collab_state,
        candidates=candidates_map,
        discovery_candidates=eff_cands if cdir is not None else None,
        drift_report=drift_report,
        focus_id=focus_id,
        root=root,
    )
    if rc == 0 and rendered_path and cdir is not None and collab_state is not None:
        _sync_model_view_candidate_readiness(
            Path(rendered_path),
            base_model,
            collab_state,
            cdir=cdir,
            root=root,
            mode=mode,
            candidate_id=candidate_id,
        )
    return rc, lines, rendered_path, pkg


def create_review_http_server(
    change_dir,
    repo_root=None,
    host: str = "127.0.0.1",
    port: int = 0,
    once: bool = False,
) -> tuple[ThreadingHTTPServer, str, str]:
    """创建仅绑定本地回环接口的一次性令牌审阅直签 HTTP 服务，返回 (server, token, url)。"""
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError(f"osmp review 仅允许绑定回环地址 127.0.0.1/localhost，拒绝绑定: {host}")

    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    plan = plan_ir.load_plan(str(cdir))
    v_rc, v_lines = plan_ir.validate_plan(plan, repo_root=str(repo), change_dir=str(cdir))
    if v_rc != 0:
        raise ValueError("\n".join(v_lines))

    token = secrets.token_urlsafe(24)
    html_path = cdir / "LOGICAL_PLAN.html"
    if not html_path.is_file():
        if not plan_ir.is_v3_plan(plan):
            plan_compile.compile_change(str(cdir), repo_root=str(repo))
        logical_view.render_html(str(cdir))

    sign_lock = threading.Lock()

    class _ReviewHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _send_bytes(self, status_code: int, content_type: str, body: bytes):
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()

        def _send_json(self, status_code: int, payload_obj: dict):
            raw = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status_code, "application/json; charset=utf-8", raw)

        def _send_html(self, status_code: int, html_text: str):
            self._send_bytes(status_code, "text/html; charset=utf-8", html_text.encode("utf-8"))

        def _validate_session_token(self, payload: dict) -> bool:
            return _validate_review_token(self.headers, payload, token)

        def do_GET(self):
            req_path = urllib.parse.urlsplit(self.path).path
            if req_path in ("", "/", "/index.html", "/LOGICAL_PLAN.html"):
                with sign_lock:
                    try:
                        logical_view.render_html(str(cdir))
                    except Exception:
                        if not html_path.is_file():
                            raise
                    raw_html = html_path.read_text(encoding="utf-8")
                live_cfg = {
                    "token": token,
                    "signUrl": "/api/sign",
                    "sign_url": "/api/sign",
                    "feedbackUrl": "/api/feedback",
                    "feedback_url": "/api/feedback",
                    "ruleUrl": "/api/rule",
                    "rule_url": "/api/rule",
                    "statusUrl": "/api/status",
                    "status_url": "/api/status",
                    "deltaUrl": "/ARCHITECTURE_DELTA.html",
                    "delta_url": "/ARCHITECTURE_DELTA.html",
                }
                cfg_json = json.dumps(live_cfg, ensure_ascii=False).replace("</", "<\\/")
                inject_tag = f"<script>window.__OSMP_LIVE_REVIEW__ = {cfg_json};</script>"
                if "</head>" in raw_html:
                    live_html = raw_html.replace("</head>", f"{inject_tag}\n</head>", 1)
                elif "</HEAD>" in raw_html:
                    live_html = raw_html.replace("</HEAD>", f"{inject_tag}\n</HEAD>", 1)
                else:
                    live_html = f"{inject_tag}\n{raw_html}"
                self._send_html(200, live_html)
                return

            if req_path == "/ARCHITECTURE_DELTA.html":
                delta_path = cdir / ".osmp" / "archify" / "ARCHITECTURE_DELTA.html"
                if delta_path.is_file():
                    self._send_html(200, delta_path.read_text(encoding="utf-8"))
                    return
                self._send_json(404, {"ok": False, "error": f"not found: {req_path}"})
                return

            if req_path == "/api/status":
                cur_plan = plan_ir.load_plan(str(cdir))
                lock_info = logical_view.lock_status_of(cdir, plan=cur_plan)
                units = plan_ir.derive_review_units(cur_plan)
                truth_envelope = plan_ir.compute_truth_envelope(str(cdir), plan=cur_plan, repo_root=str(repo))
                pending_fb = _pending_feedback_summary(cdir, truth_envelope["plan_semantic_sha256"])
                ce_file = cdir / ".osmp" / "counterexamples.json"
                has_ce = ce_file.is_file()
                ce_count = 0
                hard_blocks_count = 0
                if has_ce:
                    try:
                        ce_raw = json.loads(ce_file.read_text(encoding="utf-8"))
                        if isinstance(ce_raw, dict):
                            ce_count = len(ce_raw.get("counterexamples") or [])
                            hard_blocks_count = len(ce_raw.get("hard_blocks") or [])
                    except (OSError, ValueError):
                        pass
                self._send_json(200, {
                    "ok": True,
                    "change": cur_plan["change"],
                    **lock_info,
                    "truth_envelope": truth_envelope,
                    "pending_feedback": pending_fb,
                    "required_units": [u["unit_id"] for u in units],
                    "stage": "STAGE_B" if has_ce else "STAGE_A",
                    "counterexamples": {
                        "count": ce_count,
                        "hard_blocks_count": hard_blocks_count,
                    },
                    "has_rulings": (cdir / ".osmp" / "rulings.json").is_file(),
                })
                return

            self._send_json(404, {"ok": False, "error": f"not found: {req_path}"})

        def do_POST(self):
            req_path = urllib.parse.urlsplit(self.path).path
            if req_path not in ("/api/sign", "/api/rule", "/api/feedback", "/api/model-feedback"):
                self._send_json(404, {"ok": False, "error": f"not found: {req_path}"})
                return

            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json(400, {"ok": False, "error": "invalid Content-Length"})
                return

            raw_body = self.rfile.read(max(0, length))
            try:
                payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except (UnicodeDecodeError, ValueError) as exc:
                self._send_json(400, {"ok": False, "error": f"invalid JSON: {exc}"})
                return

            if not isinstance(payload, dict):
                self._send_json(400, {"ok": False, "error": "JSON body must be an object"})
                return

            if not self._validate_session_token(payload):
                err_lines = []
                if fail(err_lines, "osmp:审阅会话令牌非法 拒绝未授权本地签字或裁决请求 (✗R42)", "osmp:审阅会话令牌非法") != 0:
                    diag = antipattern.diagnose_lines(err_lines)
                    self._send_json(403, {
                        "ok": False,
                        "error": err_lines[0],
                        "lines": err_lines,
                        "diagnosis": diag,
                    })
                    return

            if req_path == "/api/model-feedback":
                with sign_lock:
                    status_code, body_obj = _handle_model_feedback_request(repo, cdir, payload)
                self._send_json(status_code, body_obj)
                if once and status_code == 200:
                    threading.Thread(target=server.shutdown, daemon=True).start()
                return

            if req_path == "/api/feedback":
                with sign_lock:
                    try:
                        cur_plan = plan_ir.load_plan(str(cdir))
                    except Exception as exc:
                        self._send_json(400, {"ok": False, "error": f"plan load failed: {exc}"})
                        return
                    cas_lines: list[str] = []
                    cas_ok, mismatched = _check_truth_envelope_cas(
                        cdir, repo, cur_plan, payload.get("envelope"), cas_lines, top_payload=payload,
                    )
                    if not cas_ok:
                        self._send_json(409, {
                            "ok": False,
                            "code": "VIEW_STALE",
                            "error": cas_lines[0],
                            "mismatched": mismatched,
                            "lines": cas_lines,
                            "diagnosis": antipattern.diagnose_lines(cas_lines),
                        })
                        return
                    fb_input = {"items": payload.get("items")}
                    rc, fb_lines, fb_out = cmd_feedback(str(cdir), fb_input, repo_root=str(repo))
                    plan_sha = plan_ir.semantic_hash(cur_plan)
                    pending_fb = _pending_feedback_summary(cdir, plan_sha)

                if rc != 0:
                    self._send_json(400, {
                        "ok": False,
                        "error": fb_lines[0] if fb_lines else "feedback rejected",
                        "lines": fb_lines,
                        "diagnosis": antipattern.diagnose_lines(fb_lines),
                    })
                    return

                fb_status = "FEEDBACK_CLEARED" if fb_out.startswith("FEEDBACK: CLEARED") else "FEEDBACK_RECORDED"
                self._send_json(200, {
                    "ok": True,
                    "status": fb_status,
                    "pending_feedback": pending_fb,
                    "lines": fb_lines,
                })
                if once:
                    threading.Thread(target=server.shutdown, daemon=True).start()
                return

            if req_path == "/api/rule":
                rulings_input = payload.get("rulings") if "rulings" in payload else payload
                with sign_lock:
                    try:
                        cur_plan = plan_ir.load_plan(str(cdir))
                    except Exception as exc:
                        self._send_json(400, {"ok": False, "error": f"plan load failed: {exc}"})
                        return
                    cas_lines = []
                    cas_ok, mismatched = _check_truth_envelope_cas(
                        cdir, repo, cur_plan, payload.get("envelope"), cas_lines, top_payload=payload,
                    )
                    if not cas_ok:
                        self._send_json(409, {
                            "ok": False,
                            "code": "VIEW_STALE",
                            "error": cas_lines[0],
                            "mismatched": mismatched,
                            "lines": cas_lines,
                            "diagnosis": antipattern.diagnose_lines(cas_lines),
                        })
                        return
                    rc, rule_lines = ephemeral_engine.apply_rulings(
                        str(cdir),
                        rulings_input,
                        repo_root=str(repo),
                    )
                    if rc == 0:
                        _safe_render_html(cdir)

                if rc != 0:
                    self._send_json(400, {
                        "ok": False,
                        "error": rule_lines[0] if rule_lines else "rule rejected",
                        "lines": rule_lines,
                        "diagnosis": antipattern.diagnose_lines(rule_lines),
                    })
                    return

                self._send_json(200, {
                    "ok": True,
                    "status": "RULED",
                    "lines": rule_lines,
                })
                if once:
                    threading.Thread(target=server.shutdown, daemon=True).start()
                return

            with sign_lock:
                try:
                    cur_plan = plan_ir.load_plan(str(cdir))
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": f"plan load failed: {exc}"})
                    return

                cas_lines = []
                cas_ok, mismatched = _check_truth_envelope_cas(
                    cdir, repo, cur_plan, payload.get("envelope"), cas_lines, top_payload=payload,
                )
                if not cas_ok:
                    self._send_json(409, {
                        "ok": False,
                        "code": "VIEW_STALE",
                        "error": cas_lines[0],
                        "mismatched": mismatched,
                        "lines": cas_lines,
                        "diagnosis": antipattern.diagnose_lines(cas_lines),
                    })
                    return

                cur_sha = plan_ir.semantic_hash(cur_plan)
                pending_fb = active_feedback_of(cdir, cur_sha)
                if pending_fb is not None:
                    fb_err_lines: list[str] = []
                    if fail(
                        fb_err_lines,
                        f"osmp:存在未决批注 当前计划快照（{cur_sha[:12]}）仍有 {len(pending_fb['items'])} 条人类原位批注待修订，拒绝签字放行 (✗R42)",
                        "osmp:存在未决批注",
                    ) != 0:
                        self._send_json(409, {
                            "ok": False,
                            "code": "FEEDBACK_PENDING",
                            "error": fb_err_lines[0],
                            "lines": fb_err_lines,
                            "diagnosis": antipattern.diagnose_lines(fb_err_lines),
                        })
                        return

                required_ids = [u["unit_id"] for u in plan_ir.derive_review_units(cur_plan)]
                approved_raw = payload.get("approved_units")
                if isinstance(approved_raw, list):
                    approved_set = {str(item) for item in approved_raw}
                    missing = [uid for uid in required_ids if uid not in approved_set]
                else:
                    missing = list(required_ids)

                if not isinstance(approved_raw, list) or len(missing) > 0:
                    err_lines = []
                    if fail(
                        err_lines,
                        f"osmp:审阅焦点未确认 尚有 {len(missing)} 个图表决策单元未批准: {', '.join(missing)} (✗R42)",
                        "osmp:审阅焦点未确认",
                    ) != 0:
                        diag = antipattern.diagnose_lines(err_lines)
                        self._send_json(400, {
                            "ok": False,
                            "error": err_lines[0],
                            "missing_units": missing,
                            "lines": err_lines,
                            "diagnosis": diag,
                        })
                        return

                rc, sign_lines = cmd_sign(
                    str(cdir),
                    given_sha=str(payload.get("sha256") or ""),
                    given_ack=str(payload.get("ack") or ""),
                    repo_root=str(repo),
                )

            if rc != 0:
                status_code = 409 if any("[osmp:存在未决批注]" in ln for ln in sign_lines) else 400
                self._send_json(status_code, {
                    "ok": False,
                    "error": sign_lines[0] if sign_lines else "sign rejected",
                    "lines": sign_lines,
                    "diagnosis": antipattern.diagnose_lines(sign_lines),
                })
                return

            self._send_json(200, {
                "ok": True,
                "status": "SIGNED",
                "lines": sign_lines,
            })
            if once:
                threading.Thread(target=server.shutdown, daemon=True).start()

    server = _ReviewHTTPServer((host, int(port)), _ReviewHandler)
    actual_port = server.server_address[1]
    url_host = "127.0.0.1" if host == "127.0.0.1" else "localhost"
    url = f"http://{url_host}:{actual_port}/"
    return server, token, url


def cmd_review_server(
    change_dir,
    repo_root=None,
    host: str = "127.0.0.1",
    port: int = 0,
    open_browser: bool = True,
    once: bool = False,
) -> tuple[int, list[str], str]:
    """启动本地回环审阅微服务端，并在浏览器中打开一次性会话令牌审阅页面。"""
    server, _token, url = create_review_http_server(
        change_dir,
        repo_root=repo_root,
        host=host,
        port=port,
        once=once,
    )
    lines = []
    cdir = Path(change_dir).resolve()
    ok(lines, f"osmp:审阅微服务端已就绪 {url} ({cdir.name})", "osmp:审阅服务就绪")
    print(f"REVIEW_SERVER_URL: {url}", flush=True)
    print(f"LOGICAL_PLAN_HTML: {cdir / 'LOGICAL_PLAN.html'}", flush=True)
    print(f"REVIEW_HINT: 请在浏览器打开 {url} 完成图表原位点批并点击「一键批准签字」", flush=True)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception as exc:
            print(f"WARN: webbrowser.open skipped: {exc}", file=sys.stderr, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0, lines, url


def create_model_review_http_server(
    change_dir=None,
    *,
    repo_root=None,
    mode: str = "project",
    candidate_id: str | None = None,
    focus_id: str | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    once: bool = False,
) -> tuple[ThreadingHTTPServer, str, str]:
    """创建仅绑定本地回环接口的一次性令牌模型审阅 HTTP 服务（token 仅内存注入，绝不落盘）。"""
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError(f"osmp model review 仅允许绑定回环地址 127.0.0.1/localhost，拒绝绑定: {host}")
    if mode not in ("project", "co_creation", "change_review"):
        raise ValueError(f"unsupported model review mode: {mode!r}")

    cdir = Path(change_dir).resolve() if change_dir else None
    if cdir is not None:
        repo = _infer_repo_root(cdir, repo_root)
        feedback_dir = cdir
        html_path = repo / "openspec" / ".generated" / "changes" / cdir.name / f"{mode}.html"
    else:
        repo = Path(repo_root).resolve() if repo_root else Path.cwd().resolve()
        feedback_dir = repo / "openspec" / ".generated" / "project-review"
        html_path = repo / "openspec" / ".generated" / "project" / f"{mode}.html"

    manifest_path = repo / discovery_engine.MODEL_DIR_REL / "manifest.json"
    if not manifest_path.is_file() and cdir is None:
        raise ValueError(f"未找到持久化项目模型: {manifest_path}")

    base_model = discovery_engine.load_model(repo, allow_empty=(cdir is not None), validate=False)
    r_rc, r_lines, rendered_out, _pkg = _render_model_view_file(
        base_model,
        root=repo,
        out_path=html_path,
        mode=mode,
        cdir=cdir,
        candidate_id=candidate_id,
        focus_id=focus_id,
        require_delta=False,
    )
    if r_rc != 0:
        raise ValueError("\n".join(r_lines) or "model view render failed")
    html_file = Path(rendered_out)
    token = secrets.token_urlsafe(24)
    req_lock = threading.Lock()

    class _ModelReviewHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _send_bytes(self, status_code: int, content_type: str, body: bytes):
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()

        def _send_json(self, status_code: int, payload_obj: dict):
            raw = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status_code, "application/json; charset=utf-8", raw)

        def _send_html(self, status_code: int, html_text: str):
            self._send_bytes(status_code, "text/html; charset=utf-8", html_text.encode("utf-8"))

        def do_GET(self):
            parsed = urllib.parse.urlsplit(self.path)
            req_path = parsed.path
            if req_path == "/plan":
                if cdir is not None:
                    plan_html = cdir / "LOGICAL_PLAN.html"
                    if not plan_html.is_file() and ((cdir / "plan.json").is_file() or (cdir / "plan.yaml").is_file()):
                        _safe_render_html(cdir)
                    if plan_html.is_file():
                        try:
                            self._send_html(200, plan_html.read_text(encoding="utf-8"))
                            return
                        except OSError:
                            self._send_json(500, {"ok": False, "error": "failed to read LOGICAL_PLAN.html"})
                            return
                self._send_json(404, {"ok": False, "error": "LOGICAL_PLAN.html not found"})
                return
            if req_path not in ("", "/", "/index.html"):
                self._send_json(404, {"ok": False, "error": f"not found: {req_path}"})
                return
            qs = urllib.parse.parse_qs(parsed.query)
            raw_mode = qs.get("mode", [mode])[0]
            req_mode = (raw_mode or "").strip()
            if req_mode not in ("project", "co_creation", "change_review"):
                self._send_json(400, {"ok": False, "error": f"unsupported model review mode: {req_mode!r}"})
                return
            raw_cand = qs.get("candidate", [None])[0]
            req_cand = raw_cand.strip() if isinstance(raw_cand, str) and raw_cand.strip() else candidate_id
            raw_focus = qs.get("focus", [None])[0]
            req_focus = raw_focus.strip() if isinstance(raw_focus, str) and raw_focus.strip() else focus_id
            with req_lock:
                try:
                    cur_model = discovery_engine.load_model(repo, allow_empty=(cdir is not None), validate=False)
                    cur_rev = discovery_engine.compute_model_revision(cur_model)
                    rc_now, _ln_now, out_now, _p = _render_model_view_file(
                        cur_model,
                        root=repo,
                        out_path=html_file,
                        mode=req_mode,
                        cdir=cdir,
                        candidate_id=req_cand,
                        focus_id=req_focus,
                        require_delta=False,
                    )
                    if rc_now != 0 or not out_now:
                        raise ValueError("model view render failed")
                    raw_html = Path(out_now).read_text(encoding="utf-8")
                except Exception:
                    self._send_json(500, {"ok": False, "error": "model view render failed"})
                    return
            live_html = logical_view.inject_model_live_session(
                raw_html,
                session_token=token,
                model_revision=cur_rev,
                endpoint="/api/model-feedback",
                mode=req_mode,
            )
            self._send_html(200, live_html)

        def do_POST(self):
            req_path = urllib.parse.urlsplit(self.path).path
            if req_path != "/api/model-feedback":
                self._send_json(404, {"ok": False, "error": f"not found: {req_path}"})
                return
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json(400, {"ok": False, "error": "invalid Content-Length"})
                return
            raw_body = self.rfile.read(max(0, length))
            try:
                payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except (UnicodeDecodeError, ValueError) as exc:
                self._send_json(400, {"ok": False, "error": f"invalid JSON: {exc}"})
                return
            if not isinstance(payload, dict):
                self._send_json(400, {"ok": False, "error": "JSON body must be an object"})
                return
            if not _validate_review_token(self.headers, payload, token):
                err_lines: list[str] = []
                if fail(err_lines, "osmp:审阅会话令牌非法 拒绝未授权模型反馈请求 (✗R42)", "osmp:审阅会话令牌非法") != 0:
                    self._send_json(403, {
                        "ok": False,
                        "code": "INVALID_TOKEN",
                        "error": err_lines[0],
                        "lines": err_lines,
                        "diagnosis": antipattern.diagnose_lines(err_lines),
                    })
                    return
            raw_payload_mode = payload.get("mode")
            if raw_payload_mode is not None and str(raw_payload_mode).strip() != "":
                eff_mode = str(raw_payload_mode).strip()
                if eff_mode not in ("project", "co_creation", "change_review"):
                    self._send_json(400, {"ok": False, "code": "INVALID_MODE", "error": f"unsupported model review mode: {eff_mode!r}"})
                    return
                payload["mode"] = eff_mode
            else:
                payload["mode"] = mode
            raw_payload_cand = str(payload.get("review_candidate_id") or "").strip()
            if not raw_payload_cand:
                payload["review_candidate_id"] = candidate_id or ""
            else:
                payload["review_candidate_id"] = raw_payload_cand
            with req_lock:
                status_code, body_obj = _handle_model_feedback_request(repo, feedback_dir, payload)
            self._send_json(status_code, body_obj)
            if once and status_code == 200:
                threading.Thread(target=server.shutdown, daemon=True).start()

    server = _ReviewHTTPServer((host, int(port)), _ModelReviewHandler)
    actual_port = server.server_address[1]
    url_host = "127.0.0.1" if host == "127.0.0.1" else "localhost"
    url = f"http://{url_host}:{actual_port}/"
    return server, token, url


def cmd_model_review_server(
    change_dir=None,
    *,
    repo_root=None,
    mode: str = "project",
    candidate_id: str | None = None,
    focus_id: str | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    open_browser: bool = True,
    once: bool = False,
) -> tuple[int, list[str], str]:
    """启动本地回环模型审阅微服务端，按对象和版本接收反馈。"""
    server, _token, url = create_model_review_http_server(
        change_dir,
        repo_root=repo_root,
        mode=mode,
        candidate_id=candidate_id,
        focus_id=focus_id,
        host=host,
        port=port,
        once=once,
    )
    lines = [f"PASS model:review 模型审阅微服务端已就绪 {url} ({mode})"]
    print(f"MODEL_REVIEW_SERVER_URL: {url}", flush=True)
    print(f"MODEL_REVIEW_MODE: {mode}", flush=True)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception as exc:
            print(f"WARN: webbrowser.open skipped: {exc}", file=sys.stderr, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0, lines, url


def _module_py_files(repo: Path, path_prefix: str) -> list:
    target = repo / path_prefix
    if target.is_file() and target.suffix == ".py":
        return [target]
    if target.is_dir():
        return sorted(target.rglob("*.py"))
    return []


def _go_module_path(repo: Path) -> str:
    gomod = repo / "go.mod"
    if not gomod.is_file():
        return ""
    text = gomod.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"(?m)^\s*module\s+(\S+)", text)
    return m.group(1).strip() if m else ""


def _module_go_files(repo: Path, path_prefix: str, all_prefixes=()) -> list:
    clean_self = path_prefix.replace("\\", "/").strip("/")
    child_prefixes = [
        p for p in (x.replace("\\", "/").strip("/") for x in all_prefixes)
        if p and p != clean_self and (not clean_self or p.startswith(clean_self + "/"))
    ]
    target = repo / clean_self if clean_self else repo
    if target.is_file() and target.suffix == ".go" and not target.name.endswith("_test.go"):
        return [target]
    if not target.is_dir():
        return []
    out = []
    for fpath in sorted(target.rglob("*.go")):
        if fpath.name.endswith("_test.go"):
            continue
        rel = fpath.relative_to(repo).as_posix()
        if any(rel == cp or rel.startswith(cp + "/") for cp in child_prefixes):
            continue
        # Skip nested independent go.mod subtrees unless path_prefix itself sits inside them
        parent = fpath.parent
        nested_mod = False
        while parent != target and parent != repo and parent in fpath.parents:
            if (parent / "go.mod").is_file():
                nested_mod = True
                break
            parent = parent.parent
        if not nested_mod:
            out.append(fpath)
    return out


def _strip_go_comments_preserve_lines(text: str) -> str:
    out = []
    i, n = 0, len(text)
    state = "NORMAL"
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if state == "NORMAL":
            if ch == "/" and nxt == "/":
                state = "LINE"
                i += 2
                continue
            if ch == "/" and nxt == "*":
                state = "BLOCK"
                out.append("  ")
                i += 2
                continue
            if ch == '"':
                state = "DQUOTE"
            elif ch == "`":
                state = "RAW"
            elif ch == "'":
                state = "RUNE"
            out.append(ch)
            i += 1
        elif state == "LINE":
            if ch == "\n":
                out.append("\n")
                state = "NORMAL"
            i += 1
        elif state == "BLOCK":
            if ch == "*" and nxt == "/":
                out.append("  ")
                state = "NORMAL"
                i += 2
            else:
                out.append("\n" if ch == "\n" else " ")
                i += 1
        elif state == "DQUOTE":
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
            else:
                if ch == '"':
                    state = "NORMAL"
                i += 1
        elif state == "RAW":
            out.append(ch)
            if ch == "`":
                state = "NORMAL"
            i += 1
        elif state == "RUNE":
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
            else:
                if ch == "'":
                    state = "NORMAL"
                i += 1
    return "".join(out)


def _iter_go_imports(fpath: Path) -> list:
    clean = _strip_go_comments_preserve_lines(fpath.read_text(encoding="utf-8", errors="replace"))
    found = []
    in_block = False
    for lineno, line in enumerate(clean.splitlines(), 1):
        stripped = line.strip()
        if not in_block:
            if re.match(r"^import\s*\(", stripped):
                in_block = ")" not in stripped
                for m in re.finditer(r'["`]([^"`]+)["`]', stripped):
                    found.append((lineno, m.group(1)))
            elif re.match(r"^import\s+", stripped):
                m = re.search(r'["`]([^"`]+)["`]', stripped)
                if m:
                    found.append((lineno, m.group(1)))
        else:
            for m in re.finditer(r'["`]([^"`]+)["`]', stripped):
                found.append((lineno, m.group(1)))
            if ")" in stripped:
                in_block = False
    return found


def _resolve_go_import_module(imp_path: str, go_mod_path: str, modules_list: list) -> str:
    if not go_mod_path:
        return ""
    best_id = ""
    best_len = -1
    for mod in modules_list:
        prefix = mod.get("path_prefix", "").replace("\\", "/").strip("/")
        if prefix.endswith(".go"):
            prefix = str(Path(prefix).parent).replace("\\", "/").strip("/.")
        pkg = f"{go_mod_path}/{prefix}" if prefix else go_mod_path
        if imp_path == pkg or imp_path.startswith(pkg + "/"):
            if len(prefix) > best_len:
                best_len = len(prefix)
                best_id = mod["id"]
    return best_id


def _go_import_matches_prefix(imp_path: str, dst_prefix: str, go_mod_path: str) -> bool:
    if not go_mod_path:
        return False
    clean = dst_prefix.replace("\\", "/").strip("/")
    if clean.endswith(".go"):
        clean = str(Path(clean).parent).replace("\\", "/").strip("/.")
    pkg = f"{go_mod_path}/{clean}" if clean else go_mod_path
    return imp_path == pkg or imp_path.startswith(pkg + "/")


def _collect_go_exported_symbols(go_files: list) -> set:
    symbols = set()
    for fpath in go_files:
        clean = _strip_go_comments_preserve_lines(fpath.read_text(encoding="utf-8", errors="replace"))
        for m in re.finditer(r"(?m)^\s*func\s+(?:\([^)]*\)\s*)?([A-Z]\w*)\s*(?:\[|\()", clean):
            symbols.add(m.group(1))
        for m in re.finditer(r"(?m)^\s*type\s+([A-Z]\w*)\b", clean):
            symbols.add(m.group(1))
        for m in re.finditer(r"(?m)^\s*(?:var|const)\s+([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)", clean):
            for name in (tok.strip() for tok in m.group(1).split(",")):
                if name and "A" <= name[0] <= "Z":
                    symbols.add(name)
        in_decl = None
        depth = 0
        for line in clean.splitlines():
            if in_decl is None:
                m_blk = re.match(r"^\s*(type|const|var)\s*\(", line)
                if m_blk:
                    delta = line.count("(") - line.count(")")
                    if delta > 0:
                        in_decl = m_blk.group(1)
                        depth = delta
                continue
            if depth == 1:
                if in_decl == "type":
                    mt = re.match(r"^\s*([A-Z]\w*)\b", line)
                    if mt:
                        symbols.add(mt.group(1))
                else:
                    mv = re.match(r"^\s*([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)", line)
                    if mv:
                        for name in (tok.strip() for tok in mv.group(1).split(",")):
                            if name and "A" <= name[0] <= "Z":
                                symbols.add(name)
            depth += line.count("(") - line.count(")")
            if depth <= 0:
                in_decl = None
                depth = 0
    return symbols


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


JS_EXTS = (".mjs", ".js", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx")
JS_TEST_RE = re.compile(r"\.(?:test|spec)\.[cm]?[jt]sx?$")
JS_REGEX_PREV_KEYWORDS = {
    "return", "case", "throw", "in", "instanceof", "typeof", "void",
    "delete", "new", "yield", "await", "of", "do", "else",
}
JS_REGEX_NON_PREV_PUNCTS = {")", "]", "}", "++", "--"}
JS_DECL_STOP_KEYWORDS = {
    "export", "import", "function", "async", "class", "const", "let", "var",
    "interface", "type", "enum", "declare", "abstract", "if", "for", "while",
    "try", "switch", "return", "throw",
}
JS_LINE_CONT_PREV = {
    "=", "+", "-", "*", "/", "%", "?", ":", ",", ".", "&&", "||", "??", "=>",
    "(", "[", "{", "&", "|", "^", "<", ">", "!", "~", "==", "===", "!=", "!==",
    "<=", ">=", "**", "?.",
}
JS_LINE_CONT_NEXT = {
    ".", "?.", "?", ":", "&&", "||", "??", "+", "-", "*", "/", "%", "**",
    "==", "===", "!=", "!==", "<=", ">=", "<", ">", "=>", "(", "[",
}


def _module_js_files(repo: Path, path_prefix: str, all_prefixes=()) -> list:
    clean_self = path_prefix.replace("\\", "/").strip("/")
    child_prefixes = [
        p for p in (x.replace("\\", "/").strip("/") for x in all_prefixes)
        if p and p != clean_self and (not clean_self or p.startswith(clean_self + "/"))
    ]
    target = repo / clean_self if clean_self else repo
    if target.is_file() and target.suffix in JS_EXTS:
        return [target]
    if not target.is_dir():
        return []
    out = []
    for fpath in sorted(target.rglob("*")):
        if not fpath.is_file() or fpath.suffix not in JS_EXTS:
            continue
        if JS_TEST_RE.search(fpath.name):
            continue
        parts = set(fpath.relative_to(repo).parts)
        if "node_modules" in parts or ".git" in parts or "__tests__" in parts:
            continue
        rel = fpath.relative_to(repo).as_posix()
        if any(rel == cp or rel.startswith(cp + "/") for cp in child_prefixes):
            continue
        out.append(fpath)
    return out


def _tokenize_js(text: str) -> list:
    tokens = []
    i, n = 0, len(text)
    lineno = 1
    brace_depth = 0
    in_template = False
    tmpl_stack = []

    def prev_allows_regex() -> bool:
        if not tokens:
            return True
        pk, pv, _ = tokens[-1]
        if pk == "IDENT":
            return pv in JS_REGEX_PREV_KEYWORDS
        if pk == "PUNCT":
            return pv not in JS_REGEX_NON_PREV_PUNCTS
        return False

    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""

        if in_template:
            if ch == "\\" and i + 1 < n:
                if nxt == "\n":
                    lineno += 1
                i += 2
                continue
            if ch == "`":
                in_template = False
                tokens.append(("OTHER", "TMPL", lineno))
                i += 1
                continue
            if ch == "$" and nxt == "{":
                tmpl_stack.append(brace_depth)
                brace_depth += 1
                in_template = False
                tokens.append(("PUNCT", "${", lineno))
                i += 2
                continue
            if ch == "\n":
                lineno += 1
            i += 1
            continue

        if ch in " \t\r\f\v":
            i += 1
            continue
        if ch == "\n":
            lineno += 1
            i += 1
            continue

        if ch == "/" and nxt == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i < n:
                if text[i] == "*" and i + 1 < n and text[i + 1] == "/":
                    i += 2
                    break
                if text[i] == "\n":
                    lineno += 1
                i += 1
            continue

        if ch == "/" and prev_allows_regex():
            start_ln = lineno
            j = i + 1
            in_cls = False
            closed = False
            while j < n and text[j] != "\n":
                cj = text[j]
                if cj == "\\" and j + 1 < n and text[j + 1] != "\n":
                    j += 2
                    continue
                if cj == "[":
                    in_cls = True
                elif cj == "]":
                    in_cls = False
                elif cj == "/" and not in_cls:
                    j += 1
                    while j < n and text[j].isalpha():
                        j += 1
                    closed = True
                    break
                j += 1
            if closed:
                tokens.append(("OTHER", "REGEX", start_ln))
                i = j
                continue

        if ch in ('"', "'"):
            quote = ch
            start_ln = lineno
            i += 1
            buf = []
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    if text[i + 1] == "\n":
                        lineno += 1
                    else:
                        buf.append(text[i + 1])
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    break
                if c == "\n":
                    lineno += 1
                buf.append(c)
                i += 1
            tokens.append(("STRING", "".join(buf), start_ln))
            continue

        if ch == "`":
            in_template = True
            i += 1
            continue

        if ch.isalpha() or ch in ("_", "$"):
            start_ln = lineno
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in ("_", "$")):
                j += 1
            tokens.append(("IDENT", text[i:j], start_ln))
            i = j
            continue

        if ch.isdigit():
            start_ln = lineno
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in ("_", ".")):
                j += 1
            tokens.append(("OTHER", text[i:j], start_ln))
            i = j
            continue

        if ch == "{":
            brace_depth += 1
            tokens.append(("PUNCT", "{", lineno))
            i += 1
            continue
        if ch == "}":
            brace_depth = max(0, brace_depth - 1)
            tokens.append(("PUNCT", "}", lineno))
            if tmpl_stack and brace_depth == tmpl_stack[-1]:
                tmpl_stack.pop()
                in_template = True
            i += 1
            continue

        three = text[i : i + 3]
        if three in ("...", "===", "!=="):
            tokens.append(("PUNCT", three, lineno))
            i += 3
            continue
        two = text[i : i + 2]
        if two in ("=>", "++", "--", "&&", "||", "??", "==", "!=", "<=", ">=", "**", "?."):
            tokens.append(("PUNCT", two, lineno))
            i += 2
            continue
        tokens.append(("PUNCT", ch, lineno))
        i += 1

    return tokens


def _iter_js_imports(fpath: Path) -> list:
    tokens = _tokenize_js(fpath.read_text(encoding="utf-8", errors="replace"))
    found = []
    n = len(tokens)
    i = 0
    while i < n:
        kind, val, ln = tokens[i]
        prev_is_dot = i > 0 and tokens[i - 1][0] == "PUNCT" and tokens[i - 1][1] in (".", "?.")

        if kind == "IDENT" and val == "import" and not prev_is_dot:
            if i + 1 < n and tokens[i + 1][0] == "STRING":
                found.append((ln, tokens[i + 1][1]))
                i += 2
                continue
            if i + 2 < n and tokens[i + 1] == ("PUNCT", "(", tokens[i + 1][2]) and tokens[i + 2][0] == "STRING":
                found.append((ln, tokens[i + 2][1]))
                i += 3
                continue
            j = i + 1
            depth = 0
            while j < n:
                jk, jv, _ = tokens[j]
                if jk == "PUNCT" and jv == "{":
                    depth += 1
                elif jk == "PUNCT" and jv == "}":
                    depth = max(0, depth - 1)
                elif depth == 0 and jk == "PUNCT" and jv == ";":
                    break
                elif depth == 0 and jk == "IDENT" and jv == "from" and j + 1 < n and tokens[j + 1][0] == "STRING":
                    found.append((ln, tokens[j + 1][1]))
                    j += 1
                    break
                elif depth == 0 and jk == "IDENT" and jv in ("import", "export", "function", "class", "const", "let", "var"):
                    break
                j += 1
            i = j + 1
            continue

        if kind == "IDENT" and val == "export" and not prev_is_dot:
            j = i + 1
            if j < n and tokens[j][0] == "IDENT" and tokens[j][1] == "type":
                j += 1
            if j < n and tokens[j][0] == "PUNCT" and tokens[j][1] in ("*", "{"):
                depth = 0
                while j < n:
                    jk, jv, _ = tokens[j]
                    if jk == "PUNCT" and jv == "{":
                        depth += 1
                    elif jk == "PUNCT" and jv == "}":
                        depth = max(0, depth - 1)
                    elif depth == 0 and jk == "PUNCT" and jv == ";":
                        break
                    elif depth == 0 and jk == "IDENT" and jv == "from" and j + 1 < n and tokens[j + 1][0] == "STRING":
                        found.append((ln, tokens[j + 1][1]))
                        j += 1
                        break
                    elif depth == 0 and jk == "IDENT" and jv in ("import", "export", "function", "class", "const", "let", "var"):
                        break
                    j += 1
                i = j + 1
                continue

        if kind == "IDENT" and val == "require" and not prev_is_dot:
            if (
                i + 3 < n
                and tokens[i + 1][0] == "PUNCT" and tokens[i + 1][1] == "("
                and tokens[i + 2][0] == "STRING"
                and tokens[i + 3][0] == "PUNCT" and tokens[i + 3][1] == ")"
            ):
                found.append((ln, tokens[i + 2][1]))
                i += 4
                continue

        i += 1
    return found


def _strip_js_ext(rel_path: str) -> str:
    clean = rel_path.replace("\\", "/").strip("/")
    for ext in JS_EXTS:
        if clean.endswith(ext):
            clean = clean[: -len(ext)]
            break
    if clean.endswith("/index"):
        clean = clean[:-6]
    return clean


def _resolve_js_import_module(imp_spec: str, fpath: Path, repo: Path, modules_list: list) -> str:
    if not imp_spec or imp_spec.startswith("node:"):
        return ""
    spec = imp_spec.split("?", 1)[0].split("#", 1)[0]
    rel_cand = None
    if spec.startswith("./") or spec.startswith("../") or spec in (".", ".."):
        try:
            resolved = (fpath.resolve().parent / spec).resolve()
            rel_cand = resolved.relative_to(repo.resolve()).as_posix()
        except ValueError:
            return ""
    elif "/" in spec and not spec.startswith("@"):
        rel_cand = spec.lstrip("/")
    else:
        return ""

    rel_no_ext = _strip_js_ext(rel_cand)
    best_id = ""
    best_len = -1
    for mod in modules_list:
        prefix = mod.get("path_prefix", "").replace("\\", "/").strip("/")
        if not prefix:
            continue
        is_file_prefix = any(prefix.endswith(ext) for ext in JS_EXTS)
        matched = False
        if is_file_prefix:
            matched = rel_cand == prefix or rel_no_ext == _strip_js_ext(prefix)
        else:
            matched = rel_cand == prefix or rel_cand.startswith(prefix + "/") or rel_no_ext == prefix
        if matched and len(prefix) > best_len:
            best_len = len(prefix)
            best_id = mod["id"]
    return best_id


def _js_import_matches_module(imp_spec: str, dst_mod: dict, fpath: Path, repo: Path, modules_list: list) -> bool:
    resolved = _resolve_js_import_module(imp_spec, fpath, repo, modules_list)
    if resolved:
        return resolved == dst_mod.get("id")
    return False


def _collect_js_pattern_names(tokens: list, idx: int, symbols: set) -> int:
    n = len(tokens)
    if idx >= n:
        return idx
    kind, val, _ = tokens[idx]
    if kind == "IDENT":
        symbols.add(val)
        return idx + 1
    if kind == "PUNCT" and val == "{":
        idx += 1
        while idx < n:
            if tokens[idx][0] == "PUNCT" and tokens[idx][1] == "}":
                return idx + 1
            if tokens[idx][0] == "PUNCT" and tokens[idx][1] in (",", "..."):
                idx += 1
                continue
            if tokens[idx][0] in ("IDENT", "STRING"):
                name_tok = tokens[idx]
                idx += 1
                if idx < n and tokens[idx][0] == "PUNCT" and tokens[idx][1] == ":":
                    idx = _collect_js_pattern_names(tokens, idx + 1, symbols)
                elif name_tok[0] == "IDENT":
                    symbols.add(name_tok[1])
            else:
                idx += 1
            if idx < n and tokens[idx][0] == "PUNCT" and tokens[idx][1] == "=":
                idx += 1
                dp = db = dk = 0
                while idx < n:
                    tk, tv, _ = tokens[idx]
                    if tk == "PUNCT":
                        if tv == "(":
                            dp += 1
                        elif tv == ")":
                            dp = max(0, dp - 1)
                        elif tv in ("{", "${"):
                            db += 1
                        elif tv == "}":
                            if dp == 0 and db == 0 and dk == 0:
                                break
                            db = max(0, db - 1)
                        elif tv == "[":
                            dk += 1
                        elif tv == "]":
                            dk = max(0, dk - 1)
                        elif tv == "," and dp == 0 and db == 0 and dk == 0:
                            break
                    idx += 1
        return idx
    if kind == "PUNCT" and val == "[":
        idx += 1
        while idx < n:
            if tokens[idx][0] == "PUNCT" and tokens[idx][1] == "]":
                return idx + 1
            if tokens[idx][0] == "PUNCT" and tokens[idx][1] in (",", "..."):
                idx += 1
                continue
            idx = _collect_js_pattern_names(tokens, idx, symbols)
            if idx < n and tokens[idx][0] == "PUNCT" and tokens[idx][1] == "=":
                idx += 1
                dp = db = dk = 0
                while idx < n:
                    tk, tv, _ = tokens[idx]
                    if tk == "PUNCT":
                        if tv == "(":
                            dp += 1
                        elif tv == ")":
                            dp = max(0, dp - 1)
                        elif tv in ("{", "${"):
                            db += 1
                        elif tv == "}":
                            db = max(0, db - 1)
                        elif tv == "[":
                            dk += 1
                        elif tv == "]":
                            if dp == 0 and db == 0 and dk == 0:
                                break
                            dk = max(0, dk - 1)
                        elif tv == "," and dp == 0 and db == 0 and dk == 0:
                            break
                    idx += 1
        return idx
    return idx + 1


def _collect_js_exported_symbols(js_files: list) -> set:
    symbols = set()
    for fpath in js_files:
        tokens = _tokenize_js(fpath.read_text(encoding="utf-8", errors="replace"))
        n = len(tokens)
        i = 0
        brace_depth = 0
        paren_depth = 0
        bracket_depth = 0

        while i < n:
            kind, val, ln = tokens[i]
            at_top = brace_depth == 0 and paren_depth == 0 and bracket_depth == 0

            if at_top and kind == "IDENT":
                if val == "export":
                    if i + 1 < n and tokens[i + 1][0] == "PUNCT" and tokens[i + 1][1] == "{":
                        j = i + 2
                        while j < n and not (tokens[j][0] == "PUNCT" and tokens[j][1] == "}"):
                            if tokens[j][0] == "IDENT" and tokens[j][1] == "type" and j + 1 < n and tokens[j + 1][0] == "IDENT":
                                j += 1
                            if j < n and tokens[j][0] == "IDENT":
                                sym = tokens[j][1]
                                j += 1
                                if j + 1 < n and tokens[j][0] == "IDENT" and tokens[j][1] == "as" and tokens[j + 1][0] == "IDENT":
                                    sym = tokens[j + 1][1]
                                    j += 2
                                symbols.add(sym)
                            else:
                                j += 1
                        i = j + 1
                        continue
                    if (
                        i + 3 < n
                        and tokens[i + 1][0] == "PUNCT" and tokens[i + 1][1] == "*"
                        and tokens[i + 2][0] == "IDENT" and tokens[i + 2][1] == "as"
                        and tokens[i + 3][0] == "IDENT"
                    ):
                        symbols.add(tokens[i + 3][1])
                        i += 4
                        continue
                    i += 1
                    continue

                if val in ("default", "declare", "abstract", "async"):
                    i += 1
                    continue

                if val == "function":
                    j = i + 1
                    if j < n and tokens[j][0] == "PUNCT" and tokens[j][1] == "*":
                        j += 1
                    if j < n and tokens[j][0] == "IDENT":
                        symbols.add(tokens[j][1])
                        i = j + 1
                        continue

                if val in ("class", "interface", "type", "enum"):
                    if i + 1 < n and tokens[i + 1][0] == "IDENT":
                        symbols.add(tokens[i + 1][1])
                        i += 2
                        continue

                if val in ("const", "let", "var"):
                    j = i + 1
                    while j < n:
                        j = _collect_js_pattern_names(tokens, j, symbols)
                        if j < n and tokens[j][0] == "PUNCT" and tokens[j][1] == ":":
                            j += 1
                            dp = db = dk = 0
                            while j < n:
                                tk, tv, _ = tokens[j]
                                if tk == "PUNCT":
                                    if tv == "(":
                                        dp += 1
                                    elif tv == ")":
                                        dp = max(0, dp - 1)
                                    elif tv in ("{", "${"):
                                        db += 1
                                    elif tv == "}":
                                        db = max(0, db - 1)
                                    elif tv == "[":
                                        dk += 1
                                    elif tv == "]":
                                        dk = max(0, dk - 1)
                                    elif tv in ("=", ",", ";") and dp == 0 and db == 0 and dk == 0:
                                        break
                                j += 1
                        if j < n and tokens[j][0] == "PUNCT" and tokens[j][1] == "=":
                            j += 1
                            dp = db = dk = 0
                            while j < n:
                                tk, tv, tln = tokens[j]
                                if dp == 0 and db == 0 and dk == 0:
                                    if tk == "PUNCT" and tv in (",", ";"):
                                        break
                                    if j > i + 1 and tln > tokens[j - 1][2]:
                                        prev_k, prev_v, _ = tokens[j - 1]
                                        if prev_v not in JS_LINE_CONT_PREV and not (tk == "PUNCT" and tv in JS_LINE_CONT_NEXT):
                                            break
                                        if tk == "IDENT" and tv in JS_DECL_STOP_KEYWORDS and prev_v not in JS_LINE_CONT_PREV:
                                            break
                                if tk == "PUNCT":
                                    if tv == "(":
                                        dp += 1
                                    elif tv == ")":
                                        dp = max(0, dp - 1)
                                    elif tv in ("{", "${"):
                                        db += 1
                                    elif tv == "}":
                                        db = max(0, db - 1)
                                    elif tv == "[":
                                        dk += 1
                                    elif tv == "]":
                                        dk = max(0, dk - 1)
                                j += 1
                        if j < n and tokens[j][0] == "PUNCT" and tokens[j][1] == ",":
                            j += 1
                            continue
                        if j < n and tokens[j][0] == "PUNCT" and tokens[j][1] == ";":
                            j += 1
                        break
                    i = j
                    continue

                if val == "exports" and i + 3 < n and tokens[i + 1][1] == "." and tokens[i + 2][0] == "IDENT" and tokens[i + 3][1] == "=":
                    symbols.add(tokens[i + 2][1])
                    i += 4
                    continue

                if val == "module" and i + 2 < n and tokens[i + 1][1] == "." and tokens[i + 2][0] == "IDENT" and tokens[i + 2][1] == "exports":
                    if i + 5 < n and tokens[i + 3][1] == "." and tokens[i + 4][0] == "IDENT" and tokens[i + 5][1] == "=":
                        symbols.add(tokens[i + 4][1])
                        i += 6
                        continue
                    if i + 4 < n and tokens[i + 3][1] == "=" and tokens[i + 4][1] == "{":
                        j = i + 5
                        db = 1
                        dp = dk = 0
                        expect_key = True
                        while j < n and db > 0:
                            tk, tv, _ = tokens[j]
                            if db == 1 and dp == 0 and dk == 0 and expect_key and tk == "IDENT":
                                if j + 1 < n and tokens[j + 1][0] == "PUNCT" and tokens[j + 1][1] in (":", ",", "}", "("):
                                    symbols.add(tv)
                                    expect_key = False
                            if tk == "PUNCT":
                                if tv in ("{", "${"):
                                    db += 1
                                elif tv == "}":
                                    db -= 1
                                elif tv == "(":
                                    dp += 1
                                elif tv == ")":
                                    dp = max(0, dp - 1)
                                elif tv == "[":
                                    dk += 1
                                elif tv == "]":
                                    dk = max(0, dk - 1)
                                elif tv == "," and db == 1 and dp == 0 and dk == 0:
                                    expect_key = True
                            j += 1
                        i = j
                        continue

            if kind == "PUNCT":
                if val in ("{", "${"):
                    brace_depth += 1
                elif val == "}":
                    brace_depth = max(0, brace_depth - 1)
                elif val == "(":
                    paren_depth += 1
                elif val == ")":
                    paren_depth = max(0, paren_depth - 1)
                elif val == "[":
                    bracket_depth += 1
                elif val == "]":
                    bracket_depth = max(0, bracket_depth - 1)
            i += 1
    return symbols


def _iter_module_imports(repo: Path, src_mod: dict, all_prefixes: list):
    prefix = src_mod.get("path_prefix", "")
    for fpath in _module_py_files(repo, prefix):
        rel = str(fpath.relative_to(repo)).replace("\\", "/")
        for lineno, cands in _iter_py_imports(fpath, repo):
            yield "py", fpath, rel, lineno, cands
    for fpath in _module_go_files(repo, prefix, all_prefixes):
        rel = str(fpath.relative_to(repo)).replace("\\", "/")
        for lineno, imp_path in _iter_go_imports(fpath):
            yield "go", fpath, rel, lineno, [imp_path]
    for fpath in _module_js_files(repo, prefix, all_prefixes):
        rel = str(fpath.relative_to(repo)).replace("\\", "/")
        for lineno, imp_spec in _iter_js_imports(fpath):
            yield "js", fpath, rel, lineno, [imp_spec]


def _import_hits_module(lang: str, cands: list, dst_mod: dict, fpath: Path, repo: Path, go_mod_path: str, modules_list: list) -> bool:
    if lang == "py":
        return any(_module_matches_import(c, dst_mod["path_prefix"], fpath, repo) for c in cands)
    if lang == "js":
        imp_spec = cands[0] if cands else ""
        return _js_import_matches_module(imp_spec, dst_mod, fpath, repo, modules_list)
    imp_path = cands[0] if cands else ""
    resolved = _resolve_go_import_module(imp_path, go_mod_path, modules_list)
    if resolved:
        return resolved == dst_mod.get("id")
    return _go_import_matches_prefix(imp_path, dst_mod.get("path_prefix", ""), go_mod_path)


def _check_forbidden_edges(repo: Path, plan: dict, lines: list) -> int:
    modules_list = [m for m in plan["architecture"].get("modules", []) if isinstance(m, dict) and m.get("id")]
    modules = {m["id"]: m for m in modules_list}
    all_prefixes = [m.get("path_prefix", "") for m in modules_list]
    go_mod_path = _go_module_path(repo)
    forbidden = plan["architecture"].get("forbidden_edges", [])
    bad = 0
    for edge in forbidden:
        src_mod = modules.get(edge.get("from"))
        dst_mod = modules.get(edge.get("to"))
        if not src_mod or not dst_mod:
            continue
        for lang, fpath, rel, lineno, cands in _iter_module_imports(repo, src_mod, all_prefixes):
            if _import_hits_module(lang, cands, dst_mod, fpath, repo, go_mod_path, modules_list):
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
    all_prefixes = [m.get("path_prefix", "") for m in modules_list]
    go_mod_path = _go_module_path(repo)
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
        for lang, fpath, rel, lineno, cands in _iter_module_imports(repo, src_mod, all_prefixes):
            if _import_hits_module(lang, cands, dst_mod, fpath, repo, go_mod_path, modules_list):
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
            for lang, fpath, rel, lineno, cands in _iter_module_imports(repo, src_mod, all_prefixes):
                for dst_mod in modules_list:
                    dst_id = dst_mod["id"]
                    if dst_id == src_id:
                        continue
                    if (src_id, dst_id) in forbid_pairs or (src_id, dst_id) in declared_pairs:
                        continue
                    if _import_hits_module(lang, cands, dst_mod, fpath, repo, go_mod_path, modules_list):
                        bad += fail(
                            lines,
                            f"osmp:未声明跨模块暗边 {rel}:{lineno} ({src_id} -> {dst_id}) (✗R43)",
                            "osmp:未声明跨模块暗边",
                        )

    for mod in modules_list:
        if mod.get("op") == "remove":
            continue
        py_files = _module_py_files(repo, mod["path_prefix"])
        go_files = _module_go_files(repo, mod["path_prefix"], all_prefixes)
        js_files = _module_js_files(repo, mod["path_prefix"], all_prefixes)
        src_files = py_files + go_files + js_files
        exported = None
        rel_default = str(src_files[0].relative_to(repo)).replace("\\", "/") if src_files else mod["path_prefix"].replace("\\", "/")
        for port in mod.get("ports") or []:
            if not isinstance(port, dict):
                continue
            pop = port.get("op")
            port_leaves = set(port.get("leaves") or [])
            should_check = (pop in ("add", "modify") and bool(port_leaves) and port_leaves.issubset(proven_set)) or (
                pop == "keep" and len(src_files) > 0
            )
            if not should_check:
                continue
            if exported is None:
                exported = set()
                if py_files:
                    exported |= _collect_exported_symbols(py_files)
                if go_files:
                    exported |= _collect_go_exported_symbols(go_files)
                if js_files:
                    exported |= _collect_js_exported_symbols(js_files)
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
    if rel_file.endswith(".go"):
        found, linenos = _extract_go_test_case_hashes(text, set(locked_cases))
    else:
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
        norm = logical_view.normalize_touch(item)
        if rel_path == norm or rel_path.startswith(norm + "/"):
            return True
    return False


def cmd_done(change_dir, order_id: str, repo_root=None) -> tuple:
    """子代理交单五重反模式围栏：写面越界、禁止依赖边、症状锚防篡改、约束注释见证、运行器真实事件。"""
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rel_cdir = _rel_change(cdir, repo)
    lines = []

    if (cdir / "plan.json").is_file() or (cdir / "plan.yaml").is_file():
        try:
            maybe_plan = plan_ir.load_plan(str(cdir))
        except Exception:
            maybe_plan = None
        if maybe_plan is not None and plan_ir.is_v3_plan(maybe_plan):
            return ephemeral_engine.done_v3(str(cdir), order_id, repo_root=str(repo))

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
    proven_hashes = _load_proven_hashes(proven_touches_file)
    baseline_hashes = lock.get("baseline_dirty_hashes") or {}
    sym_test_file = (lock.get("symptom_ast") or {}).get("test_file", "")

    # 同轮就绪单写面按连通分量互斥，同仓并发时兄弟单未落账的脏文件归其自身交单围栏裁决
    sibling_touches = [rel for item in ready if item["wo_id"] != order_id for rel in item["touches"]]

    bad = 0

    # 围栏 ①：Git 写面白名单（✗R17）
    for dirty_rel in _git_dirty_files(repo):
        if dirty_rel == rel_cdir or dirty_rel.startswith(rel_cdir + "/"):
            continue
        if sym_test_file and dirty_rel == sym_test_file:
            continue
        if _matches_whitelist(dirty_rel, wo["touches"]) or _matches_whitelist(dirty_rel, sibling_touches):
            continue
        cur_hash = _file_state_token(repo / dirty_rel)
        if proven_hashes.get(dirty_rel) == cur_hash or baseline_hashes.get(dirty_rel) == cur_hash:
            continue
        bad += fail(
            lines,
            f"osmp:写面越界 {dirty_rel}:1 不属于工单 {order_id} 白名单 (✗R17)",
            "osmp:写面越界",
        )

    # 围栏 ②：架构阻断依赖边（✗R02）
    bad += _check_forbidden_edges(repo, plan, lines)
    bad += _check_architecture_refinement(repo, plan, proven | set(wo["leaves"]), lines)

    # 围栏 ③：已锁定首日症状锚 AST 零篡改（✗R38）
    bad += _check_symptom_ast_fence(repo, lock, lines)

    # 围栏 ④：约束性注释见证检查（✗R37；已物理删除的写面条目不计范围文件缺失）
    existing_touches = [rel for rel in wo["touches"] if (repo / rel).is_file()]
    c_rc, c_lines = comments.check_change(str(cdir), root=str(repo), files=existing_touches)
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

    latest_proven = _load_proven_hashes(proven_touches_file)
    dirty_after = _git_dirty_files(repo)
    snap_targets = _expand_touch_snapshot_targets(repo, wo["touches"], dirty_after, rel_cdir=rel_cdir)
    for key in list(latest_proven):
        if _matches_whitelist(key, wo["touches"]):
            kp = repo / key
            if kp.is_dir() or any(d.startswith(key + "/") for d in dirty_after):
                latest_proven.pop(key, None)
            elif kp.is_file():
                latest_proven[key] = _file_state_token(kp)
    latest_proven.update(_snapshot_file_hashes(repo, snap_targets))
    proven_touches_file.write_text(
        json.dumps(latest_proven, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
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


_OPENSPEC_FALLBACK_CANDIDATES = (
    "/opt/homebrew/opt/node@24/bin/openspec",
    "/opt/homebrew/opt/node@22/bin/openspec",
    "/opt/homebrew/opt/node@20/bin/openspec",
    "/opt/homebrew/bin/openspec",
    "/usr/local/bin/openspec",
)


def cmd_doctor(repo_root=None) -> tuple[int, list[str], str]:
    """自检 python3/git/node&archify/openspec 运行时依赖，不登记也不调用 verdict fail/ok。"""
    rc = 0
    lines: list[str] = []

    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if sys.version_info >= (3, 9):
        lines.append(f"PASS doctor:python {sys.executable} ({py_ver})")
    else:
        lines.append(f"FAIL doctor:python 需要 Python >= 3.9，当前 {sys.executable} ({py_ver})")
        rc = 1

    try:
        git_proc = subprocess.run(
            ["git", "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if git_proc.returncode == 0:
            git_out = (git_proc.stdout or git_proc.stderr).strip().splitlines()
            lines.append(f"PASS doctor:git {git_out[0] if git_out else 'ok'}")
        else:
            git_err = (git_proc.stderr or git_proc.stdout).strip().splitlines()
            detail = git_err[0] if git_err else f"exit {git_proc.returncode}"
            lines.append(f"FAIL doctor:git 不可用: {detail}（请安装 git 并确保在 PATH 中）")
            rc = 1
    except (OSError, subprocess.SubprocessError) as exc:
        lines.append(f"FAIL doctor:git 不可用: {exc}（请安装 git 并确保在 PATH 中）")
        rc = 1

    cli_cmd, cli_err = logical_view.resolve_archify_cli()
    if not cli_cmd:
        reason = cli_err or "未找到可用 Node>=18 或 Archify CLI"
        lines.append(
            f"FAIL doctor:archify {reason}（请安装 Node>=18 与 tt-a1i/archify v3.4+，或设置 OSMP_ARCHIFY_BIN 指向 archify 可执行文件或 archify.mjs）"
        )
        rc = 1
    else:
        archify_ver = logical_view._archify_version_salt(cli_cmd)
        try:
            doc_proc = subprocess.run(
                [*cli_cmd, "doctor"],
                capture_output=True,
                text=True,
                timeout=10,
                env=logical_view._archify_env(),
            )
            if doc_proc.returncode == 0:
                node_match = re.search(r"Node\.js\s+(v?\d+(?:\.\d+)*)", doc_proc.stdout or "")
                ver_info = f"{archify_ver}, node={node_match.group(1)}" if node_match else archify_ver
                lines.append(f"PASS doctor:archify {' '.join(cli_cmd)} ({ver_info})")
            else:
                doc_err = (doc_proc.stderr or doc_proc.stdout).strip().splitlines()
                detail = doc_err[0] if doc_err else f"exit {doc_proc.returncode}"
                lines.append(
                    f"FAIL doctor:archify {' '.join(cli_cmd)} 运行自检失败: {detail}"
                    "（请检查 Node>=18 与 Archify 安装，或设置 OSMP_ARCHIFY_BIN）"
                )
                rc = 1
        except (OSError, subprocess.SubprocessError) as exc:
            lines.append(
                f"FAIL doctor:archify {' '.join(cli_cmd)} 运行自检失败: {exc}"
                "（请检查 Node>=18 与 Archify 安装，或设置 OSMP_ARCHIFY_BIN）"
            )
            rc = 1

    openspec_bin = shutil.which("openspec")
    if not openspec_bin:
        for cand in _OPENSPEC_FALLBACK_CANDIDATES:
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                openspec_bin = cand
                break
    if not openspec_bin:
        lines.append("WARN doctor:openspec 未检测到 openspec CLI（v3 osmp fold 不强依赖，v2 archive 需安装）")
    else:
        try:
            os_proc = subprocess.run(
                [openspec_bin, "--version"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if os_proc.returncode == 0:
                os_out = (os_proc.stdout or os_proc.stderr).strip().splitlines()
                ver_label = os_out[0] if os_out else "ok"
                lines.append(f"PASS doctor:openspec {openspec_bin} ({ver_label})")
            else:
                os_err = (os_proc.stderr or os_proc.stdout).strip().splitlines()
                detail = os_err[0] if os_err else f"exit {os_proc.returncode}"
                lines.append(
                    f"WARN doctor:openspec 检测到 {openspec_bin} 但不可运行: {detail}"
                    "（v3 osmp fold 不强依赖，v2 archive 需修复或安装）"
                )
        except (OSError, subprocess.SubprocessError) as exc:
            lines.append(
                f"WARN doctor:openspec 检测到 {openspec_bin} 但不可运行: {exc}"
                "（v3 osmp fold 不强依赖，v2 archive 需修复或安装）"
            )

    lines.extend(_check_deployed_skill_copies(Path(SCRIPTS_DIR).resolve().parent))

    out_lines = ["DOCTOR: OK" if rc == 0 else "DOCTOR: FAIL"]
    if repo_root is not None:
        out_lines.append(f"REPO_ROOT: {Path(repo_root).resolve()}")
    out_lines.extend(lines)
    return rc, lines, "\n".join(out_lines) + "\n"


def _check_deployed_skill_copies(skill_root: Path) -> list[str]:
    """比对当前源码仓与已部署技能运行副本的关键文件 SHA-256；漂移仅发 WARN，不阻断 doctor。"""
    src_root = skill_root.resolve()
    raw_env = os.environ.get("OSMP_DEPLOYED_SKILL_DIRS")
    candidate_dirs: list[Path] = []
    if raw_env is not None:
        if not raw_env.strip():
            return ["PASS doctor:runtime_copy no external deployed copy"]
        for part in raw_env.split(os.pathsep):
            clean = part.strip()
            if clean:
                candidate_dirs.append(Path(clean).expanduser())
    else:
        skills_home = Path.home() / ".qoder" / "skills"
        if skills_home.is_dir():
            for match in sorted(skills_home.glob("openspec-multilevel-planning*")):
                if match.is_dir():
                    candidate_dirs.append(match)

    seen_real: set[Path] = set()
    external_dirs: list[Path] = []
    for cand in candidate_dirs:
        if not cand.is_dir():
            continue
        real = cand.resolve()
        if real == src_root or real in seen_real:
            continue
        seen_real.add(real)
        external_dirs.append(cand)

    if not external_dirs:
        return ["PASS doctor:runtime_copy no external deployed copy"]

    rel_files: list[Path] = []
    for fixed in ("SKILL.md", "references/commands.md", "scripts/validate.sh"):
        if (src_root / fixed).is_file():
            rel_files.append(Path(fixed))
    scripts_dir = src_root / "scripts"
    if scripts_dir.is_dir():
        for py_file in sorted(scripts_dir.glob("*.py")):
            if py_file.is_file():
                rel_files.append(py_file.relative_to(src_root))

    src_hashes = {rel: _sha256_file(src_root / rel) for rel in rel_files}
    out_lines: list[str] = []
    for ext_dir in external_dirs:
        drifted = 0
        for rel, expected_sha in src_hashes.items():
            dst_file = ext_dir / rel
            if not dst_file.is_file():
                drifted += 1
                continue
            try:
                if _sha256_file(dst_file) != expected_sha:
                    drifted += 1
            except OSError:
                drifted += 1
        if drifted == 0:
            out_lines.append(f"PASS doctor:runtime_copy {ext_dir} (in sync)")
        else:
            out_lines.append(
                f"WARN doctor:runtime_copy {ext_dir} 检测到 {drifted} 个文件与当前源码仓不一致，收尾请同步部署副本"
            )
    return out_lines


_MODEL_USAGE = (
    "usage: osmp.py model <init|status|validate|inspect|drift|render|preview|diff|contribute|research|compile|explore-plan|feedback-resolve|recover|review> "
    "[args...] [--root DIR | --repo DIR] [--json]\n"
    "  init [--from-plan PATH] [--project NAME] [--unknown-scope SCOPE ...] [--contributor NAME]\n"
    "  status\n"
    "  validate\n"
    "  inspect [OBJECT_ID] [--kind KIND] [--domain DOM] [--text QUERY] [--trace]\n"
    "  drift [--scan-dir DIR ...] [--fail-on-drift]\n"
    "  render [--out PATH] [--mode project|co_creation|change_review] [--change-dir DIR] [--candidate ID] [--focus OBJ_ID]\n"
    "  preview <change-dir> [--candidate ID] [--out PATH] [--mode change_review|co_creation] [--focus OBJ_ID] [--no-render]\n"
    "  diff <change-dir> [--candidate ID] [--against CAND_B]\n"
    "  contribute <change-dir> --kind fact|hypothesis|preference|question|confirmation --quote TEXT --contributor NAME "
    "[--content TEXT_OR_JSON] [--target ID ...] [--dep K=V ...] [--mode single_request|rough_idea|full_proposal|exploration_only]\n"
    "  research <change-dir> <register|budget|counter-evidence|collect|merge|terminate|list> [args...]\n"
    "  compile <change-dir> [--candidate ID] [--out PATH] [--why TEXT]\n"
    "  explore-plan [<change-dir>] [--intent TEXT] [--mode MODE]\n"
    "  feedback-resolve <change-dir> --feedback-id ID --status STATUS [--note TEXT] [--contributor NAME] [--linked-ref REF] [--resolved-in-revision REV]\n"
    "  recover\n"
    "  review [change-dir] [--mode project|co_creation|change_review] [--candidate ID] [--focus OBJ_ID] "
    "[--host HOST] [--port PORT] [--no-browser] [--once]"
)


def _extract_model_common_flags(argv: list[str]) -> tuple[list[str], Path | None, bool, str | None]:
    rest: list[str] = []
    root_override: Path | None = None
    as_json = False
    idx = 0
    while idx < len(argv):
        tok = argv[idx]
        if tok == "--json":
            as_json = True
            idx += 1
            continue
        if tok in ("--root", "--repo", "--repo-root"):
            if idx + 1 >= len(argv):
                return [], None, as_json, f"missing value for {tok}"
            root_override = Path(argv[idx + 1]).resolve()
            idx += 2
            continue
        matched_eq = False
        for flag in ("--root=", "--repo=", "--repo-root="):
            if tok.startswith(flag):
                val = tok[len(flag):].strip()
                if not val:
                    return [], None, as_json, f"empty value for {flag[:-1]}"
                root_override = Path(val).resolve()
                idx += 1
                matched_eq = True
                break
        if matched_eq:
            continue
        rest.append(tok)
        idx += 1
    return rest, root_override, as_json, None


def _parse_text_or_json(raw: str):
    stripped = raw.strip()
    if stripped and stripped[0] in ("{", "[", '"'):
        try:
            return json.loads(stripped)
        except ValueError:
            return raw
    return raw


def _model_output(rc: int, payload: dict, text_lines: list[str], *, as_json: bool) -> tuple[int, list[str], str]:
    if as_json:
        return rc, text_lines, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    return rc, text_lines, "\n".join(text_lines) + ("\n" if text_lines else "")


def _model_error(
    subcmd: str,
    message: str,
    *,
    code: str = "model_error",
    as_json: bool = False,
    rc: int = 1,
    extra: dict | None = None,
) -> tuple[int, list[str], str]:
    lines = [f"FAIL model:{subcmd} [{code}] {message}"]
    payload = {"ok": False, "command": subcmd, "code": code, "error": message}
    if extra:
        payload.update(extra)
    return _model_output(rc, payload, lines, as_json=as_json)


def _model_cmd_init(args: list[str], root: Path, *, as_json: bool) -> tuple[int, list[str], str]:
    from_plan = None
    project = ""
    unknown_scopes: list[str] = []
    contributor = "init"
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--from-plan" and idx + 1 < len(args):
            from_plan = args[idx + 1]
            idx += 2
        elif tok.startswith("--from-plan="):
            from_plan = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--project" and idx + 1 < len(args):
            project = args[idx + 1]
            idx += 2
        elif tok.startswith("--project="):
            project = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--unknown-scope" and idx + 1 < len(args):
            unknown_scopes.append(args[idx + 1])
            idx += 2
        elif tok.startswith("--unknown-scope="):
            unknown_scopes.append(tok.split("=", 1)[1])
            idx += 1
        elif tok == "--contributor" and idx + 1 < len(args):
            contributor = args[idx + 1]
            idx += 2
        elif tok.startswith("--contributor="):
            contributor = tok.split("=", 1)[1]
            idx += 1
        else:
            return _model_error("init", f"unknown or incomplete argument: {tok}", code="usage_error", as_json=as_json, rc=2)

    plan_arg = None
    if from_plan is not None:
        fp = Path(from_plan)
        if fp.is_absolute() or fp.exists():
            plan_arg = fp.resolve()
        elif (root / fp).exists():
            plan_arg = (root / fp).resolve()
        else:
            plan_arg = fp

    try:
        model = discovery_engine.init_model(
            root,
            from_plan=plan_arg,
            project=project,
            unknown_scopes=unknown_scopes or None,
            contributor=contributor,
        )
        validation = discovery_engine.validate_model(model, root=root)
        rev = discovery_engine.compute_model_revision(model)
    except Exception as exc:
        code = getattr(exc, "code", type(exc).__name__)
        return _model_error("init", str(exc), code=str(code), as_json=as_json, rc=1)

    summary = validation.get("summary") or {}
    payload = {
        "ok": True,
        "command": "init",
        "root": str(root),
        "model_dir": str(root / discovery_engine.MODEL_DIR_REL),
        "revision": rev,
        "baseline_state": (model.get("manifest") or {}).get("baseline_state", ""),
        "object_count": summary.get("object_count", 0),
        "counts_by_kind": summary.get("counts_by_kind", {}),
        "unknown_scopes": (model.get("manifest") or {}).get("unknown_scopes", []),
    }
    lines = [
        f"PASS model:init root={root} revision={rev[:12]} objects={payload['object_count']} baseline={payload['baseline_state']}",
    ]
    return _model_output(0, payload, lines, as_json=as_json)


def _model_cmd_status(args: list[str], root: Path, *, as_json: bool) -> tuple[int, list[str], str]:
    if args:
        return _model_error("status", f"unexpected argument: {args[0]}", code="usage_error", as_json=as_json, rc=2)
    manifest_path = root / discovery_engine.MODEL_DIR_REL / "manifest.json"
    pub_state = ephemeral_engine.model_fold.inspect_publish_state(root)
    if not manifest_path.is_file():
        payload = {
            "ok": True,
            "command": "status",
            "root": str(root),
            "exists": False,
            "valid": False,
            "baseline_state": "absent",
            "revision": "",
            "object_count": 0,
            "counts_by_kind": {},
            "unknown_scopes": [],
            "publish_needs_recovery": bool(pub_state.get("needs_recovery")),
            "publish_state": pub_state,
        }
        lines = [
            f"MODEL_STATUS: absent root={root} publish_needs_recovery={str(payload['publish_needs_recovery']).lower()}",
        ]
        return _model_output(0, payload, lines, as_json=as_json)

    try:
        model = discovery_engine.load_model(root, allow_empty=False, validate=False)
        rev = discovery_engine.compute_model_revision(model)
        validation = discovery_engine.validate_model(model, root=root)
    except Exception as exc:
        return _model_error(
            "status",
            str(exc),
            code=type(exc).__name__,
            as_json=as_json,
            rc=1,
            extra={
                "root": str(root),
                "exists": True,
                "valid": False,
                "publish_needs_recovery": bool(pub_state.get("needs_recovery")),
                "publish_state": pub_state,
            },
        )

    manifest = model.get("manifest") or {}
    summary = validation.get("summary") or {}
    payload = {
        "ok": True,
        "command": "status",
        "root": str(root),
        "exists": True,
        "valid": bool(validation.get("ok")),
        "baseline_state": manifest.get("baseline_state", ""),
        "revision": rev,
        "object_count": summary.get("object_count", 0),
        "counts_by_kind": summary.get("counts_by_kind", {}),
        "unknown_scopes": manifest.get("unknown_scopes", []),
        "error_count": summary.get("error_count", 0),
        "warning_count": summary.get("warning_count", 0),
        "publish_needs_recovery": bool(pub_state.get("needs_recovery")),
        "publish_state": pub_state,
    }
    lines = [
        f"MODEL_STATUS: present valid={str(payload['valid']).lower()} baseline={payload['baseline_state']} "
        f"revision={rev[:12]} objects={payload['object_count']} "
        f"unknown_scopes={len(payload['unknown_scopes'])} "
        f"publish_needs_recovery={str(payload['publish_needs_recovery']).lower()}",
    ]
    if summary.get("counts_by_kind"):
        counts_str = ", ".join(f"{k}={v}" for k, v in sorted(summary["counts_by_kind"].items()))
        lines.append(f"COUNTS_BY_KIND: {counts_str}")
    return _model_output(0, payload, lines, as_json=as_json)


def _model_cmd_validate(args: list[str], root: Path, *, as_json: bool) -> tuple[int, list[str], str]:
    if args:
        return _model_error("validate", f"unexpected argument: {args[0]}", code="usage_error", as_json=as_json, rc=2)
    try:
        model = discovery_engine.load_model(root, allow_empty=False, validate=False)
        report = discovery_engine.validate_model(model, root=root)
        rev = discovery_engine.compute_model_revision(model)
    except discovery_engine.ModelValidationError as exc:
        errs = getattr(exc, "errors", []) or [{"code": "invalid_model", "message": str(exc)}]
        lines = [f"FAIL model:validate [{e.get('code', 'invalid_model')}] {e.get('message', '')}" for e in errs]
        payload = {"ok": False, "command": "validate", "root": str(root), "errors": errs, "warnings": [], "summary": {}}
        return _model_output(1, payload, lines, as_json=as_json)
    except Exception as exc:
        return _model_error("validate", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)

    errors = report.get("errors") or []
    warnings = report.get("warnings") or []
    summary = report.get("summary") or {}
    payload = {
        "ok": bool(report.get("ok")),
        "command": "validate",
        "root": str(root),
        "revision": rev,
        "errors": errors,
        "warnings": warnings,
        "summary": summary,
    }
    if not report.get("ok"):
        lines = [
            f"FAIL model:validate [{e.get('code', 'error')}] {e.get('message', '')}"
            + (f" ({e.get('field') or e.get('path')})" if (e.get("field") or e.get("path")) else "")
            for e in errors
        ]
        return _model_output(1, payload, lines, as_json=as_json)
    lines = [
        f"PASS model:validate root={root} revision={rev[:12]} objects={summary.get('object_count', 0)} warnings={len(warnings)}",
    ]
    return _model_output(0, payload, lines, as_json=as_json)


def _model_cmd_inspect(args: list[str], root: Path, *, as_json: bool) -> tuple[int, list[str], str]:
    object_id = None
    kind = None
    domain = None
    text = None
    do_trace = False
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--trace":
            do_trace = True
            idx += 1
        elif tok == "--kind" and idx + 1 < len(args):
            kind = args[idx + 1]
            idx += 2
        elif tok.startswith("--kind="):
            kind = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--domain" and idx + 1 < len(args):
            domain = args[idx + 1]
            idx += 2
        elif tok.startswith("--domain="):
            domain = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--text" and idx + 1 < len(args):
            text = args[idx + 1]
            idx += 2
        elif tok.startswith("--text="):
            text = tok.split("=", 1)[1]
            idx += 1
        elif tok.startswith("-"):
            return _model_error("inspect", f"unknown or incomplete argument: {tok}", code="usage_error", as_json=as_json, rc=2)
        elif object_id is None:
            object_id = tok
            idx += 1
        else:
            return _model_error("inspect", f"unexpected positional argument: {tok}", code="usage_error", as_json=as_json, rc=2)

    try:
        model = discovery_engine.load_model(root, allow_empty=False, validate=False)
        rev = discovery_engine.compute_model_revision(model)
        res = discovery_engine.query_model(model, object_id, kind=kind, domain=domain, text=text)
    except Exception as exc:
        return _model_error("inspect", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)

    if object_id is not None and res.get("total", 0) == 0:
        return _model_error("inspect", f"object not found: {object_id}", code="NOT_FOUND", as_json=as_json, rc=1)

    payload: dict = {
        "ok": True,
        "command": "inspect",
        "root": str(root),
        "revision": rev,
        "query": {"object_id": object_id, "kind": kind, "domain": domain, "text": text, "trace": do_trace},
        **res,
    }
    try:
        if object_id is not None:
            payload["trace"] = discovery_engine.trace_object(model, object_id, root=root)
        elif do_trace:
            payload["traces"] = {
                str(item["id"]): discovery_engine.trace_object(model, str(item["id"]), root=root)
                for item in (res.get("items") or [])
                if isinstance(item, dict) and item.get("id")
            }
    except Exception as exc:
        return _model_error("inspect", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)

    lines = [f"MODEL_INSPECT: total={res.get('total', 0)} revision={rev[:12]}"]
    for item in res.get("items") or []:
        if isinstance(item, dict):
            label = item.get("title") or item.get("name") or item.get("label") or ""
            lines.append(f"  - [{item.get('kind', '')}] {item.get('id', '')} {label}".rstrip())
    if "trace" in payload:
        chain = payload["trace"].get("chain") or []
        lines.append(f"TRACE_EDGES: {len(chain)}")
    return _model_output(0, payload, lines, as_json=as_json)


def _model_cmd_drift(args: list[str], root: Path, *, as_json: bool) -> tuple[int, list[str], str]:
    scan_dirs: list[str] = []
    fail_on_drift = False
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--fail-on-drift":
            fail_on_drift = True
            idx += 1
        elif tok == "--scan-dir" and idx + 1 < len(args):
            scan_dirs.append(args[idx + 1])
            idx += 2
        elif tok.startswith("--scan-dir="):
            scan_dirs.append(tok.split("=", 1)[1])
            idx += 1
        else:
            return _model_error("drift", f"unknown or incomplete argument: {tok}", code="usage_error", as_json=as_json, rc=2)

    try:
        model = discovery_engine.load_model(root, allow_empty=False, validate=False)
        report = discovery_engine.detect_drift(model, root, scan_dirs=scan_dirs or None)
    except Exception as exc:
        return _model_error("drift", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)

    has_drift = bool(report.get("has_drift"))
    rc = 1 if (fail_on_drift and has_drift) else 0
    payload = {
        "ok": rc == 0,
        "command": "drift",
        "root": str(root),
        **report,
    }
    findings = report.get("findings") or []
    lines = [
        f"MODEL_DRIFT: has_drift={str(has_drift).lower()} findings={len(findings)} "
        f"impacted={len(report.get('impacted_object_ids') or [])} revision={str(report.get('revision') or '')[:12]}",
    ]
    for fnd in findings:
        if isinstance(fnd, dict):
            lines.append(f"  - [{fnd.get('category', '')}] {fnd.get('object_id', '')}: {fnd.get('detail', '')}")
    return _model_output(rc, payload, lines, as_json=as_json)


def _model_cmd_render(args: list[str], root: Path, *, as_json: bool) -> tuple[int, list[str], str]:
    out_arg = None
    mode = "project"
    change_dir = None
    candidate_id = None
    focus_id = None
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--out" and idx + 1 < len(args):
            out_arg = args[idx + 1]
            idx += 2
        elif tok.startswith("--out="):
            out_arg = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--mode" and idx + 1 < len(args):
            mode = args[idx + 1]
            idx += 2
        elif tok.startswith("--mode="):
            mode = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--change-dir" and idx + 1 < len(args):
            change_dir = args[idx + 1]
            idx += 2
        elif tok.startswith("--change-dir="):
            change_dir = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--candidate" and idx + 1 < len(args):
            candidate_id = args[idx + 1]
            idx += 2
        elif tok.startswith("--candidate="):
            candidate_id = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--focus" and idx + 1 < len(args):
            focus_id = args[idx + 1]
            idx += 2
        elif tok.startswith("--focus="):
            focus_id = tok.split("=", 1)[1]
            idx += 1
        else:
            return _model_error("render", f"unknown or incomplete argument: {tok}", code="usage_error", as_json=as_json, rc=2)

    if mode not in ("project", "co_creation", "change_review"):
        return _model_error("render", f"unsupported mode: {mode}", code="usage_error", as_json=as_json, rc=2)

    cdir = Path(change_dir).resolve() if change_dir else None
    folder = Path("changes") / cdir.name if cdir else Path("project")
    out_path = Path(out_arg).resolve() if out_arg else root / "openspec" / ".generated" / folder / f"{mode}.html"
    try:
        base_model = discovery_engine.load_model(root, allow_empty=cdir is not None, validate=False)
        rev = discovery_engine.compute_model_revision(base_model)
        r_rc, r_lines, rendered_out, _pkg = _render_model_view_file(
            base_model,
            root=root,
            out_path=out_path,
            mode=mode,
            cdir=cdir,
            candidate_id=candidate_id,
            focus_id=focus_id,
            require_delta=False,
        )
    except Exception as exc:
        return _model_error("render", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)

    if r_rc != 0:
        payload = {"ok": False, "command": "render", "root": str(root), "mode": mode, "lines": r_lines, "error": "; ".join(r_lines)}
        return _model_output(1, payload, r_lines or ["FAIL model:render failed"], as_json=as_json)

    payload = {
        "ok": True,
        "command": "render",
        "root": str(root),
        "mode": mode,
        "revision": rev,
        "output": rendered_out,
        "lines": r_lines,
    }
    lines = [f"PASS model:render mode={mode} output={rendered_out} revision={rev[:12]}"]
    return _model_output(0, payload, lines, as_json=as_json)


def _model_cmd_preview(args: list[str], root_override: Path | None, *, as_json: bool) -> tuple[int, list[str], str]:
    change_arg = None
    candidate_id = None
    out_arg = None
    mode = "change_review"
    focus_id = None
    no_render = False
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--no-render":
            no_render = True
            idx += 1
        elif tok == "--candidate" and idx + 1 < len(args):
            candidate_id = args[idx + 1]
            idx += 2
        elif tok.startswith("--candidate="):
            candidate_id = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--out" and idx + 1 < len(args):
            out_arg = args[idx + 1]
            idx += 2
        elif tok.startswith("--out="):
            out_arg = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--mode" and idx + 1 < len(args):
            mode = args[idx + 1]
            idx += 2
        elif tok.startswith("--mode="):
            mode = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--focus" and idx + 1 < len(args):
            focus_id = args[idx + 1]
            idx += 2
        elif tok.startswith("--focus="):
            focus_id = tok.split("=", 1)[1]
            idx += 1
        elif tok.startswith("-"):
            return _model_error("preview", f"unknown or incomplete argument: {tok}", code="usage_error", as_json=as_json, rc=2)
        elif change_arg is None:
            change_arg = tok
            idx += 1
        else:
            return _model_error("preview", f"unexpected positional argument: {tok}", code="usage_error", as_json=as_json, rc=2)

    if not change_arg:
        return _model_error("preview", "missing required <change-dir>", code="usage_error", as_json=as_json, rc=2)
    if mode not in ("change_review", "co_creation"):
        return _model_error("preview", f"unsupported preview mode: {mode}", code="usage_error", as_json=as_json, rc=2)

    cdir = Path(change_arg).resolve()
    repo = _infer_repo_root(cdir, str(root_override) if root_override else None)
    out_path = Path(out_arg).resolve() if out_arg else (repo / "openspec" / ".generated" / "changes" / cdir.name / "preview.html")

    try:
        base_model = discovery_engine.load_model(repo, allow_empty=True, validate=False)
        delta_obj, delta_src = _resolve_change_candidate_delta(base_model, cdir, root=repo, candidate_id=candidate_id)
        if delta_obj is None:
            return _model_error("preview", f"no candidate delta or plan found under {cdir}", code="NOT_FOUND", as_json=as_json, rc=1)
        eff_cid = candidate_id or str(delta_obj.get("candidate_id") or "") or None
        pkg = discovery_engine.create_candidate(
            base_model,
            delta_obj,
            candidate_id=eff_cid,
            root=repo,
            strict_base_revision=False,
            validate=False,
        )
        validation = discovery_engine.validate_model(pkg["model"], root=repo)
        rendered_out = ""
        if not no_render:
            collab_state = discovery_engine.load_collaboration_state(cdir) if _has_collab_state(cdir) else None
            cands = {pkg["candidate_id"]: pkg}
            r_rc, r_lines, rendered_out = logical_view.render_model_html(
                base_model,
                output_path=out_path,
                mode=mode,
                target_model=pkg["model"],
                delta=delta_obj,
                collab_state=collab_state,
                candidates=cands,
                change_dir=cdir,
                candidate_id=candidate_id,
                drift_report=discovery_engine.detect_drift(base_model, repo),
                focus_id=focus_id,
                root=repo,
            )
            if r_rc != 0:
                return _model_output(
                    1,
                    {"ok": False, "command": "preview", "error": "; ".join(r_lines), "lines": r_lines},
                    r_lines or ["FAIL model:preview render failed"],
                    as_json=as_json,
                )
            if rendered_out and collab_state is not None:
                _sync_model_view_candidate_readiness(
                    Path(rendered_out),
                    base_model,
                    collab_state,
                    cdir=cdir,
                    root=repo,
                    mode=mode,
                    candidate_id=candidate_id,
                )
    except Exception as exc:
        return _model_error("preview", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)

    diff = pkg["diff"]
    impact = pkg["impact"]
    payload = {
        "ok": True,
        "command": "preview",
        "root": str(repo),
        "change_dir": str(cdir),
        "mode": mode,
        "source": delta_src,
        "candidate_id": pkg["candidate_id"],
        "base_revision": pkg["base_revision"],
        "candidate_revision": pkg["candidate_revision"],
        "freshness": pkg["freshness"],
        "validation_ok": bool(validation.get("ok")),
        "validation_errors": validation.get("errors") or [],
        "diff": diff,
        "impact": impact,
        "rendered": not no_render,
        "output": rendered_out,
    }
    lines = [
        f"PASS model:preview candidate={pkg['candidate_id']} source={delta_src} "
        f"base={pkg['base_revision'][:12]} target={pkg['candidate_revision'][:12]} "
        f"fresh={str(bool((pkg.get('freshness') or {}).get('fresh', True))).lower()} "
        f"validation_ok={str(payload['validation_ok']).lower()} "
        f"changed={len(diff.get('changed_ids') or [])} impacted={len(impact.get('impacted_ids') or [])}",
    ]
    if rendered_out:
        lines.append(f"PREVIEW_OUTPUT: {rendered_out}")
    return _model_output(0, payload, lines, as_json=as_json)


def _model_cmd_diff(args: list[str], root_override: Path | None, *, as_json: bool) -> tuple[int, list[str], str]:
    change_arg = None
    cand_a = None
    cand_b = None
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--candidate" and idx + 1 < len(args):
            cand_a = args[idx + 1]
            idx += 2
        elif tok.startswith("--candidate="):
            cand_a = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--against" and idx + 1 < len(args):
            cand_b = args[idx + 1]
            idx += 2
        elif tok.startswith("--against="):
            cand_b = tok.split("=", 1)[1]
            idx += 1
        elif tok.startswith("-"):
            return _model_error("diff", f"unknown or incomplete argument: {tok}", code="usage_error", as_json=as_json, rc=2)
        elif change_arg is None:
            change_arg = tok
            idx += 1
        else:
            return _model_error("diff", f"unexpected positional argument: {tok}", code="usage_error", as_json=as_json, rc=2)

    if not change_arg:
        return _model_error("diff", "missing required <change-dir>", code="usage_error", as_json=as_json, rc=2)

    cdir = Path(change_arg).resolve()
    repo = _infer_repo_root(cdir, str(root_override) if root_override else None)
    try:
        base_model = discovery_engine.load_model(repo, allow_empty=True, validate=False)
        delta_a, src_a = _resolve_change_candidate_delta(base_model, cdir, root=repo, candidate_id=cand_a)
        if delta_a is None:
            return _model_error("diff", f"no candidate delta or plan found under {cdir}", code="NOT_FOUND", as_json=as_json, rc=1)
        cid_a = cand_a or str(delta_a.get("candidate_id") or "") or "candidate-a"
        pkg_a = discovery_engine.create_candidate(
            base_model,
            delta_a,
            candidate_id=cid_a,
            root=repo,
            strict_base_revision=False,
            validate=False,
        )
        if cand_b is not None:
            delta_b = discovery_engine.load_delta(cdir, candidate_id=cand_b)
            pkg_b = discovery_engine.create_candidate(
                base_model,
                delta_b,
                candidate_id=cand_b,
                root=repo,
                strict_base_revision=False,
                validate=False,
            )
            ab_diff = discovery_engine.diff_models(pkg_a["model"], pkg_b["model"])
            ab_impact = discovery_engine.compute_impact_closure(pkg_a["model"], ab_diff["changed_ids"], target_model=pkg_b["model"])
            pair_conflicts = discovery_engine.detect_conflicts(base_model, delta_a, delta_b)
            comparison = discovery_engine.compare_candidates(
                base_model,
                {cid_a: pkg_a, cand_b: pkg_b},
                root=repo,
            )
            payload = {
                "ok": True,
                "command": "diff",
                "mode": "candidate_vs_candidate",
                "root": str(repo),
                "change_dir": str(cdir),
                "candidate_a": cid_a,
                "candidate_b": cand_b,
                "diff": ab_diff,
                "impact": ab_impact,
                "conflicts": pair_conflicts,
                "comparison": {
                    "base_revision": comparison.get("base_revision"),
                    "has_any_conflict": comparison.get("has_any_conflict"),
                    "pairwise_conflicts": comparison.get("pairwise_conflicts"),
                    "preserved_ids": comparison.get("preserved_ids"),
                },
            }
            lines = [
                f"MODEL_DIFF: {cid_a} vs {cand_b} changed={len(ab_diff.get('changed_ids') or [])} "
                f"impacted={len(ab_impact.get('impacted_ids') or [])} "
                f"has_conflicts={str(bool(pair_conflicts.get('has_conflicts'))).lower()}",
            ]
            return _model_output(0, payload, lines, as_json=as_json)

        validation = discovery_engine.validate_model(pkg_a["model"], root=repo)
        diff = pkg_a["diff"]
        impact = pkg_a["impact"]
        payload = {
            "ok": True,
            "command": "diff",
            "mode": "baseline_vs_candidate",
            "root": str(repo),
            "change_dir": str(cdir),
            "source": src_a,
            "candidate_id": pkg_a["candidate_id"],
            "base_revision": pkg_a["base_revision"],
            "candidate_revision": pkg_a["candidate_revision"],
            "freshness": pkg_a["freshness"],
            "validation_ok": bool(validation.get("ok")),
            "validation_errors": validation.get("errors") or [],
            "diff": diff,
            "impact": impact,
            "conflicts": {"has_conflicts": False, "conflicts": []},
        }
        lines = [
            f"MODEL_DIFF: baseline({pkg_a['base_revision'][:12]}) -> {pkg_a['candidate_id']}({pkg_a['candidate_revision'][:12]}) "
            f"changed={len(diff.get('changed_ids') or [])} impacted={len(impact.get('impacted_ids') or [])} "
            f"fresh={str(bool((pkg_a.get('freshness') or {}).get('fresh', True))).lower()}",
        ]
        return _model_output(0, payload, lines, as_json=as_json)
    except Exception as exc:
        return _model_error("diff", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)


def _model_cmd_contribute(args: list[str], root_override: Path | None, *, as_json: bool) -> tuple[int, list[str], str]:
    change_arg = None
    kind = None
    quote = None
    contributor = None
    content_raw = None
    targets: list[str] = []
    deps: dict[str, str] = {}
    mode = "single_request"
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--kind" and idx + 1 < len(args):
            kind = args[idx + 1]
            idx += 2
        elif tok.startswith("--kind="):
            kind = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--quote" and idx + 1 < len(args):
            quote = args[idx + 1]
            idx += 2
        elif tok.startswith("--quote="):
            quote = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--contributor" and idx + 1 < len(args):
            contributor = args[idx + 1]
            idx += 2
        elif tok.startswith("--contributor="):
            contributor = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--content" and idx + 1 < len(args):
            content_raw = args[idx + 1]
            idx += 2
        elif tok.startswith("--content="):
            content_raw = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--target" and idx + 1 < len(args):
            targets.append(args[idx + 1])
            idx += 2
        elif tok.startswith("--target="):
            targets.append(tok.split("=", 1)[1])
            idx += 1
        elif tok == "--dep" and idx + 1 < len(args):
            kv = args[idx + 1]
            if "=" not in kv or not kv.split("=", 1)[0].strip():
                return _model_error("contribute", f"invalid --dep format (expected K=V): {kv}", code="usage_error", as_json=as_json, rc=2)
            k, v = kv.split("=", 1)
            deps[k.strip()] = v
            idx += 2
        elif tok.startswith("--dep="):
            kv = tok.split("=", 1)[1]
            if "=" not in kv or not kv.split("=", 1)[0].strip():
                return _model_error("contribute", f"invalid --dep format (expected K=V): {kv}", code="usage_error", as_json=as_json, rc=2)
            k, v = kv.split("=", 1)
            deps[k.strip()] = v
            idx += 1
        elif tok == "--mode" and idx + 1 < len(args):
            mode = args[idx + 1]
            idx += 2
        elif tok.startswith("--mode="):
            mode = tok.split("=", 1)[1]
            idx += 1
        elif tok.startswith("-"):
            return _model_error("contribute", f"unknown or incomplete argument: {tok}", code="usage_error", as_json=as_json, rc=2)
        elif change_arg is None:
            change_arg = tok
            idx += 1
        else:
            return _model_error("contribute", f"unexpected positional argument: {tok}", code="usage_error", as_json=as_json, rc=2)

    if not change_arg or not kind or quote is None or not contributor:
        return _model_error(
            "contribute",
            "missing required arguments: <change-dir> --kind --quote --contributor",
            code="usage_error",
            as_json=as_json,
            rc=2,
        )
    if kind not in discovery_engine.CONTRIBUTION_KINDS:
        return _model_error("contribute", f"unsupported kind: {kind}", code="usage_error", as_json=as_json, rc=2)
    if mode not in discovery_engine.ENTRY_MODES:
        return _model_error("contribute", f"unsupported mode: {mode}", code="usage_error", as_json=as_json, rc=2)

    cdir = Path(change_arg).resolve()
    repo = _infer_repo_root(cdir, str(root_override) if root_override else None)
    content_val = _parse_text_or_json(content_raw) if content_raw is not None else {"text": quote}

    try:
        _base_model, state, _created = _load_or_init_collab(cdir, repo, mode=mode, contributor=contributor)
        if kind == "confirmation":
            if not targets:
                raise discovery_engine.CollaborationError(
                    "confirmation contribution requires at least one --target",
                    code="missing_target_ids",
                )
            records = []
            for tid in targets:
                records.append(
                    discovery_engine.confirm_target(
                        state,
                        target_id=tid,
                        content=content_val,
                        dependency_versions=deps or None,
                        contributor=contributor,
                        raw_quote=quote,
                        entry_kind="confirmation",
                    )
                )
            saved_paths = discovery_engine.save_collaboration_state(cdir, state)
            result_obj = records[0] if len(records) == 1 else records
        else:
            entry = discovery_engine.record_contribution(
                state,
                kind=kind,
                content=content_val,
                raw_quote=quote,
                contributor=contributor,
                target_ids=targets or None,
                dependency_versions=deps or None,
            )
            saved_paths = discovery_engine.save_collaboration_state(cdir, state)
            result_obj = entry
    except discovery_engine.QuestionCannotConfirmError as exc:
        return _model_error("contribute", str(exc), code=exc.code, as_json=as_json, rc=1)
    except discovery_engine.CollaborationError as exc:
        return _model_error("contribute", str(exc), code=exc.code, as_json=as_json, rc=1)
    except Exception as exc:
        return _model_error("contribute", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)

    payload = {
        "ok": True,
        "command": "contribute",
        "change_dir": str(cdir),
        "kind": kind,
        "result": result_obj,
        "state_paths": {k: str(v) for k, v in saved_paths.items()},
    }
    rec_id = ""
    if isinstance(result_obj, dict):
        rec_id = str(result_obj.get("confirmation_id") or result_obj.get("contribution_id") or "")
    lines = [f"PASS model:contribute kind={kind} id={rec_id} contributor={contributor}"]
    return _model_output(0, payload, lines, as_json=as_json)


def _model_cmd_research(args: list[str], root_override: Path | None, *, as_json: bool) -> tuple[int, list[str], str]:
    if len(args) < 2:
        return _model_error(
            "research",
            "usage: osmp.py model research <change-dir> <register|budget|counter-evidence|collect|merge|terminate|list> [args...]",
            code="usage_error",
            as_json=as_json,
            rc=2,
        )
    cdir = Path(args[0]).resolve()
    action = args[1]
    rest = args[2:]
    repo = _infer_repo_root(cdir, str(root_override) if root_override else None)

    if action == "list":
        if rest:
            return _model_error("research", f"unexpected argument for list: {rest[0]}", code="usage_error", as_json=as_json, rc=2)
        if not _has_collab_state(cdir):
            payload = {"ok": True, "command": "research", "action": "list", "tasks": [], "total": 0}
            return _model_output(0, payload, ["MODEL_RESEARCH: total=0"], as_json=as_json)
        try:
            state = discovery_engine.load_collaboration_state(cdir)
        except Exception as exc:
            return _model_error("research", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)
        tasks = list(state.get("research") or [])
        payload = {"ok": True, "command": "research", "action": "list", "tasks": tasks, "total": len(tasks)}
        lines = [f"MODEL_RESEARCH: total={len(tasks)}"]
        for t in tasks:
            if isinstance(t, dict):
                lines.append(
                    f"  - {t.get('research_id', '')} status={t.get('status', '')} "
                    f"merged={str(bool(t.get('merged'))).lower()} late={str(bool(t.get('late_arrival'))).lower()} "
                    f"topic={t.get('topic', '')}"
                )
        return _model_output(0, payload, lines, as_json=as_json)

    try:
        if action == "register":
            topic = question = counter_hyp = ""
            contributor = "agent"
            targets: list[str] = []
            blocks: list[str] = []
            budget: dict = {}
            independent = True
            idx = 0
            while idx < len(rest):
                tok = rest[idx]
                if tok == "--topic" and idx + 1 < len(rest):
                    topic = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--topic="):
                    topic = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--question" and idx + 1 < len(rest):
                    question = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--question="):
                    question = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--target" and idx + 1 < len(rest):
                    targets.append(rest[idx + 1])
                    idx += 2
                elif tok.startswith("--target="):
                    targets.append(tok.split("=", 1)[1])
                    idx += 1
                elif tok == "--blocks-decision" and idx + 1 < len(rest):
                    blocks.append(rest[idx + 1])
                    idx += 2
                elif tok.startswith("--blocks-decision="):
                    blocks.append(tok.split("=", 1)[1])
                    idx += 1
                elif tok == "--max-steps" and idx + 1 < len(rest):
                    budget["max_steps"] = int(rest[idx + 1])
                    idx += 2
                elif tok.startswith("--max-steps="):
                    budget["max_steps"] = int(tok.split("=", 1)[1])
                    idx += 1
                elif tok == "--max-seconds" and idx + 1 < len(rest):
                    budget["max_seconds"] = float(rest[idx + 1])
                    idx += 2
                elif tok.startswith("--max-seconds="):
                    budget["max_seconds"] = float(tok.split("=", 1)[1])
                    idx += 1
                elif tok == "--max-items" and idx + 1 < len(rest):
                    budget["max_items"] = int(rest[idx + 1])
                    idx += 2
                elif tok.startswith("--max-items="):
                    budget["max_items"] = int(tok.split("=", 1)[1])
                    idx += 1
                elif tok == "--counter-hypothesis" and idx + 1 < len(rest):
                    counter_hyp = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--counter-hypothesis="):
                    counter_hyp = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--contributor" and idx + 1 < len(rest):
                    contributor = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--contributor="):
                    contributor = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--independent":
                    independent = True
                    idx += 1
                elif tok == "--blocking":
                    independent = False
                    idx += 1
                else:
                    return _model_error("research", f"unknown or incomplete argument for register: {tok}", code="usage_error", as_json=as_json, rc=2)
            if not topic or not question:
                return _model_error("research", "register requires --topic and --question", code="usage_error", as_json=as_json, rc=2)
            _bm, state, _created = _load_or_init_collab(cdir, repo, contributor=contributor)
            result = discovery_engine.register_research(
                state,
                topic=topic,
                question=question,
                target_ids=targets or None,
                budget=budget or None,
                owner=contributor,
                counter_hypothesis=counter_hyp,
                independent=independent,
                blocks_decision_ids=blocks or None,
            )
            paths = discovery_engine.save_collaboration_state(cdir, state)
            payload = {"ok": True, "command": "research", "action": action, "task": result, "state_paths": {k: str(v) for k, v in paths.items()}}
            return _model_output(0, payload, [f"PASS model:research register id={result['research_id']} status={result['status']}"], as_json=as_json)

        if action == "budget":
            res_id = ""
            steps = 1
            seconds = 0.0
            items = 0
            idx = 0
            while idx < len(rest):
                tok = rest[idx]
                if tok == "--id" and idx + 1 < len(rest):
                    res_id = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--id="):
                    res_id = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--steps" and idx + 1 < len(rest):
                    steps = int(rest[idx + 1])
                    idx += 2
                elif tok.startswith("--steps="):
                    steps = int(tok.split("=", 1)[1])
                    idx += 1
                elif tok == "--seconds" and idx + 1 < len(rest):
                    seconds = float(rest[idx + 1])
                    idx += 2
                elif tok.startswith("--seconds="):
                    seconds = float(tok.split("=", 1)[1])
                    idx += 1
                elif tok == "--items" and idx + 1 < len(rest):
                    items = int(rest[idx + 1])
                    idx += 2
                elif tok.startswith("--items="):
                    items = int(tok.split("=", 1)[1])
                    idx += 1
                else:
                    return _model_error("research", f"unknown or incomplete argument for budget: {tok}", code="usage_error", as_json=as_json, rc=2)
            if not res_id:
                return _model_error("research", "budget requires --id", code="usage_error", as_json=as_json, rc=2)
            state = discovery_engine.load_collaboration_state(cdir)
            try:
                result = discovery_engine.consume_research_budget(state, res_id, steps=steps, seconds=seconds, items=items)
            except discovery_engine.ResearchBudgetExceededError as exc:
                discovery_engine.save_collaboration_state(cdir, state)
                return _model_error("research", str(exc), code=exc.code, as_json=as_json, rc=1, extra={"action": action, "details": exc.details})
            paths = discovery_engine.save_collaboration_state(cdir, state)
            payload = {"ok": True, "command": "research", "action": action, "task": result, "state_paths": {k: str(v) for k, v in paths.items()}}
            return _model_output(0, payload, [f"PASS model:research budget id={res_id} status={result['status']}"], as_json=as_json)

        if action == "counter-evidence":
            res_id = claim = evidence_raw = quote = ""
            contributor = "agent"
            targets = []
            refutes = True
            idx = 0
            while idx < len(rest):
                tok = rest[idx]
                if tok == "--id" and idx + 1 < len(rest):
                    res_id = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--id="):
                    res_id = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--claim" and idx + 1 < len(rest):
                    claim = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--claim="):
                    claim = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--evidence" and idx + 1 < len(rest):
                    evidence_raw = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--evidence="):
                    evidence_raw = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--quote" and idx + 1 < len(rest):
                    quote = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--quote="):
                    quote = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--contributor" and idx + 1 < len(rest):
                    contributor = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--contributor="):
                    contributor = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--target" and idx + 1 < len(rest):
                    targets.append(rest[idx + 1])
                    idx += 2
                elif tok.startswith("--target="):
                    targets.append(tok.split("=", 1)[1])
                    idx += 1
                elif tok == "--no-refute":
                    refutes = False
                    idx += 1
                else:
                    return _model_error("research", f"unknown or incomplete argument for counter-evidence: {tok}", code="usage_error", as_json=as_json, rc=2)
            if not res_id or not claim or not evidence_raw:
                return _model_error("research", "counter-evidence requires --id, --claim, and --evidence", code="usage_error", as_json=as_json, rc=2)
            state = discovery_engine.load_collaboration_state(cdir)
            result = discovery_engine.record_counter_evidence(
                state,
                res_id,
                claim=claim,
                evidence=_parse_text_or_json(evidence_raw),
                refutes_hypothesis=refutes,
                contributor=contributor,
                raw_quote=quote,
                target_ids=targets or None,
            )
            paths = discovery_engine.save_collaboration_state(cdir, state)
            payload = {"ok": True, "command": "research", "action": action, "counter_evidence": result, "state_paths": {k: str(v) for k, v in paths.items()}}
            return _model_output(0, payload, [f"PASS model:research counter-evidence id={res_id} ce={result['counter_evidence_id']}"], as_json=as_json)

        if action == "collect":
            res_id = conclusion = ""
            contributor = "agent"
            findings: list = []
            ev_refs: list[str] = []
            late_flag = None
            idx = 0
            while idx < len(rest):
                tok = rest[idx]
                if tok == "--id" and idx + 1 < len(rest):
                    res_id = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--id="):
                    res_id = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--finding" and idx + 1 < len(rest):
                    findings.append(_parse_text_or_json(rest[idx + 1]))
                    idx += 2
                elif tok.startswith("--finding="):
                    findings.append(_parse_text_or_json(tok.split("=", 1)[1]))
                    idx += 1
                elif tok == "--conclusion" and idx + 1 < len(rest):
                    conclusion = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--conclusion="):
                    conclusion = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--evidence" and idx + 1 < len(rest):
                    ev_refs.append(rest[idx + 1])
                    idx += 2
                elif tok.startswith("--evidence="):
                    ev_refs.append(tok.split("=", 1)[1])
                    idx += 1
                elif tok == "--contributor" and idx + 1 < len(rest):
                    contributor = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--contributor="):
                    contributor = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--late":
                    late_flag = True
                    idx += 1
                else:
                    return _model_error("research", f"unknown or incomplete argument for collect: {tok}", code="usage_error", as_json=as_json, rc=2)
            if not res_id:
                return _model_error("research", "collect requires --id", code="usage_error", as_json=as_json, rc=2)
            state = discovery_engine.load_collaboration_state(cdir)
            result = discovery_engine.collect_research(
                state,
                res_id,
                findings=findings,
                conclusion=conclusion,
                evidence_refs=ev_refs or None,
                arrived_late=late_flag,
                contributor=contributor,
            )
            paths = discovery_engine.save_collaboration_state(cdir, state)
            payload = {"ok": True, "command": "research", "action": action, "task": result, "state_paths": {k: str(v) for k, v in paths.items()}}
            return _model_output(0, payload, [f"PASS model:research collect id={res_id} status={result['status']} late={str(bool(result.get('late_arrival'))).lower()}"], as_json=as_json)

        if action == "merge":
            res_id = note = ""
            resolution = "integrate"
            contributor = "agent"
            target_updates = None
            idx = 0
            while idx < len(rest):
                tok = rest[idx]
                if tok == "--id" and idx + 1 < len(rest):
                    res_id = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--id="):
                    res_id = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--resolution" and idx + 1 < len(rest):
                    resolution = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--resolution="):
                    resolution = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--note" and idx + 1 < len(rest):
                    note = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--note="):
                    note = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--contributor" and idx + 1 < len(rest):
                    contributor = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--contributor="):
                    contributor = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--target-updates" and idx + 1 < len(rest):
                    parsed_tu = json.loads(rest[idx + 1])
                    if not isinstance(parsed_tu, dict):
                        raise ValueError("--target-updates must be a JSON object")
                    target_updates = parsed_tu
                    idx += 2
                elif tok.startswith("--target-updates="):
                    parsed_tu = json.loads(tok.split("=", 1)[1])
                    if not isinstance(parsed_tu, dict):
                        raise ValueError("--target-updates must be a JSON object")
                    target_updates = parsed_tu
                    idx += 1
                else:
                    return _model_error("research", f"unknown or incomplete argument for merge: {tok}", code="usage_error", as_json=as_json, rc=2)
            if not res_id:
                return _model_error("research", "merge requires --id", code="usage_error", as_json=as_json, rc=2)
            state = discovery_engine.load_collaboration_state(cdir)
            result = discovery_engine.merge_research(
                state,
                res_id,
                resolution=resolution,
                target_updates=target_updates,
                contributor=contributor,
                note=note,
            )
            paths = discovery_engine.save_collaboration_state(cdir, state)
            payload = {"ok": True, "command": "research", "action": action, "task": result, "state_paths": {k: str(v) for k, v in paths.items()}}
            return _model_output(0, payload, [f"PASS model:research merge id={res_id} status={result['status']}"], as_json=as_json)

        if action == "terminate":
            res_id = reason = ""
            outcome = "terminated"
            contributor = "agent"
            idx = 0
            while idx < len(rest):
                tok = rest[idx]
                if tok == "--id" and idx + 1 < len(rest):
                    res_id = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--id="):
                    res_id = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--reason" and idx + 1 < len(rest):
                    reason = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--reason="):
                    reason = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--outcome" and idx + 1 < len(rest):
                    outcome = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--outcome="):
                    outcome = tok.split("=", 1)[1]
                    idx += 1
                elif tok == "--contributor" and idx + 1 < len(rest):
                    contributor = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--contributor="):
                    contributor = tok.split("=", 1)[1]
                    idx += 1
                else:
                    return _model_error("research", f"unknown or incomplete argument for terminate: {tok}", code="usage_error", as_json=as_json, rc=2)
            if not res_id or not reason:
                return _model_error("research", "terminate requires --id and --reason", code="usage_error", as_json=as_json, rc=2)
            state = discovery_engine.load_collaboration_state(cdir)
            result = discovery_engine.terminate_research(
                state,
                res_id,
                reason=reason,
                outcome=outcome,
                contributor=contributor,
            )
            paths = discovery_engine.save_collaboration_state(cdir, state)
            payload = {"ok": True, "command": "research", "action": action, "task": result, "state_paths": {k: str(v) for k, v in paths.items()}}
            return _model_output(0, payload, [f"PASS model:research terminate id={res_id} status={result['status']}"], as_json=as_json)

        return _model_error("research", f"unsupported research action: {action}", code="usage_error", as_json=as_json, rc=2)
    except discovery_engine.CollaborationError as exc:
        return _model_error("research", str(exc), code=exc.code, as_json=as_json, rc=1)
    except ValueError as exc:
        return _model_error("research", str(exc), code="invalid_value", as_json=as_json, rc=1)
    except Exception as exc:
        return _model_error("research", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)


def _model_cmd_recover(args: list[str], root: Path, *, as_json: bool) -> tuple[int, list[str], str]:
    if args:
        return _model_error("recover", f"unexpected argument: {args[0]}", code="usage_error", as_json=as_json, rc=2)
    try:
        res = ephemeral_engine.model_fold.recover_publish(root)
    except Exception as exc:
        return _model_error("recover", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)
    payload = {"ok": True, "command": "recover", "root": str(root), **res}
    lines = [
        f"PASS model:recover status={res.get('status', '')} recovered={str(bool(res.get('recovered'))).lower()} "
        f"restored_revision={str(res.get('restored_revision') or '')[:12]}",
    ]
    return _model_output(0, payload, lines, as_json=as_json)


def _model_cmd_review(args: list[str], root_override: Path | None) -> tuple[int, list[str], str]:
    change_arg = None
    mode = "project"
    candidate_id = None
    focus_id = None
    host = "127.0.0.1"
    port = 0
    open_browser = True
    once = False
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--no-browser":
            open_browser = False
            idx += 1
        elif tok == "--once":
            once = True
            idx += 1
        elif tok == "--mode" and idx + 1 < len(args):
            mode = args[idx + 1]
            idx += 2
        elif tok.startswith("--mode="):
            mode = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--candidate" and idx + 1 < len(args):
            candidate_id = args[idx + 1]
            idx += 2
        elif tok.startswith("--candidate="):
            candidate_id = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--focus" and idx + 1 < len(args):
            focus_id = args[idx + 1]
            idx += 2
        elif tok.startswith("--focus="):
            focus_id = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--host" and idx + 1 < len(args):
            host = args[idx + 1]
            idx += 2
        elif tok.startswith("--host="):
            host = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--port" and idx + 1 < len(args):
            try:
                port = int(args[idx + 1])
            except ValueError:
                return 2, [f"FAIL model:review invalid --port: {args[idx + 1]}"], f"FAIL model:review invalid --port: {args[idx + 1]}\n"
            idx += 2
        elif tok.startswith("--port="):
            try:
                port = int(tok.split("=", 1)[1])
            except ValueError:
                return 2, [f"FAIL model:review invalid --port: {tok}"], f"FAIL model:review invalid --port: {tok}\n"
            idx += 1
        elif tok.startswith("-"):
            return 2, [f"FAIL model:review unknown argument: {tok}"], f"FAIL model:review unknown argument: {tok}\n"
        elif change_arg is None:
            change_arg = tok
            idx += 1
        else:
            return 2, [f"FAIL model:review unexpected positional argument: {tok}"], f"FAIL model:review unexpected positional argument: {tok}\n"

    try:
        rc, lines, url = cmd_model_review_server(
            change_arg,
            repo_root=str(root_override) if root_override else None,
            mode=mode,
            candidate_id=candidate_id,
            focus_id=focus_id,
            host=host,
            port=port,
            open_browser=open_browser,
            once=once,
        )
        return rc, lines, f"{url}\n"
    except ValueError as exc:
        return 2, [f"FAIL model:review {exc}"], f"FAIL model:review {exc}\n"
    except Exception as exc:
        return 1, [f"FAIL model:review {exc}"], f"FAIL model:review {exc}\n"


def _model_cmd_compile(args: list[str], root_override: Path | None, *, as_json: bool = False) -> tuple[int, list[str], str]:
    change_arg = None
    candidate_id = None
    out_arg = None
    why_arg = None
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--candidate":
            if idx + 1 >= len(args):
                return _model_error("compile", "missing value for --candidate", code="usage_error", as_json=as_json, rc=2)
            candidate_id = args[idx + 1]
            idx += 2
        elif tok.startswith("--candidate="):
            candidate_id = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--out":
            if idx + 1 >= len(args):
                return _model_error("compile", "missing value for --out", code="usage_error", as_json=as_json, rc=2)
            out_arg = args[idx + 1]
            idx += 2
        elif tok.startswith("--out="):
            out_arg = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--why":
            if idx + 1 >= len(args):
                return _model_error("compile", "missing value for --why", code="usage_error", as_json=as_json, rc=2)
            why_arg = args[idx + 1]
            idx += 2
        elif tok.startswith("--why="):
            why_arg = tok.split("=", 1)[1]
            idx += 1
        elif tok.startswith("-"):
            return _model_error("compile", f"unknown argument: {tok}", code="usage_error", as_json=as_json, rc=2)
        elif change_arg is None:
            change_arg = tok
            idx += 1
        else:
            return _model_error("compile", f"unexpected positional argument: {tok}", code="usage_error", as_json=as_json, rc=2)

    if not change_arg:
        return _model_error("compile", "missing required <change-dir>", code="usage_error", as_json=as_json, rc=2)

    cdir = Path(change_arg).resolve()
    repo = _infer_repo_root(cdir, str(root_override) if root_override else None)
    out_path = Path(out_arg).resolve() if out_arg else (cdir / "plan.json")

    try:
        base_model = discovery_engine.load_model(repo, allow_empty=True, validate=False)
        has_collab = _has_collab_state(cdir)
        if has_collab:
            collab_state = discovery_engine.load_collaboration_state(cdir)
        else:
            collab_state = discovery_engine.init_collaboration(
                base_model,
                change=cdir.name,
                mode="single_request",
                contributor="compile",
            )
            eff_cands, _src_conflicts = discovery_engine.load_effective_candidates(cdir, collab_state)
            if not eff_cands:
                return _model_error(
                    "compile",
                    f"no collaboration state or model delta/candidates found under {cdir}",
                    code="NOT_FOUND",
                    as_json=as_json,
                    rc=1,
                )

        existing_plan = None
        if out_path.is_file():
            try:
                if out_path.suffix.lower() in (".yaml", ".yml"):
                    existing_plan = plan_ir.safe_load_yaml(out_path.read_text(encoding="utf-8"))
                else:
                    existing_plan = json.loads(out_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                return _model_error(
                    "compile",
                    f"failed to parse existing plan {out_path}: {exc}",
                    code="invalid_existing_plan",
                    as_json=as_json,
                    rc=1,
                )
            if not isinstance(existing_plan, dict):
                return _model_error(
                    "compile",
                    f"existing plan root must be an object: {out_path}",
                    code="invalid_existing_plan",
                    as_json=as_json,
                    rc=1,
                )

        compiled = plan_ir.compile_target_to_plan(
            base_model,
            collab_state,
            candidate_id=candidate_id,
            change=cdir.name,
            why=why_arg,
            existing_plan=existing_plan,
            change_dir=cdir,
            root=repo,
        )
    except plan_ir.PlanCompilationBlockedError as exc:
        blockers = list(getattr(exc, "blockers", None) or [])
        state_name = str((getattr(exc, "actions", None) or {}).get("state") or "")
        lines = [f"FAIL model:compile [compilation_blocked] {exc}"]
        for blk in blockers:
            if isinstance(blk, dict):
                kind = str(blk.get("kind") or "blocker")
                detail = str(blk.get("detail") or blk.get("title") or blk.get("code") or json.dumps(blk, ensure_ascii=False))
                lines.append(f"  BLOCKER [{kind}] {detail}")
            else:
                lines.append(f"  BLOCKER {blk}")
        payload = {
            "ok": False,
            "command": "compile",
            "code": "compilation_blocked",
            "error": str(exc),
            "state": state_name,
            "blockers": blockers,
            "change_dir": str(cdir),
        }
        return _model_output(1, payload, lines, as_json=as_json)
    except Exception as exc:
        return _model_error("compile", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)

    _atomic_write_json(out_path, compiled)
    artifacts_compiled = False
    if out_path == (cdir / "plan.json").resolve():
        v_rc, _v_lines = plan_ir.validate_plan(compiled, repo_root=str(repo), change_dir=str(cdir))
        if v_rc == 0:
            c_rc, _c_lines = plan_compile.compile_change(str(cdir), repo_root=str(repo))
            artifacts_compiled = c_rc == 0

    mb = compiled.get("model_binding") if isinstance(compiled.get("model_binding"), dict) else {}
    payload = {
        "ok": True,
        "command": "compile",
        "change_dir": str(cdir),
        "out": str(out_path),
        "compiled_artifacts": artifacts_compiled,
        "model_binding": {
            "base_revision": str(mb.get("base_revision") or ""),
            "selected_candidate": mb.get("selected_candidate"),
            "target_revision": str(mb.get("target_revision") or ""),
            "delta_digest": str(mb.get("delta_digest") or ""),
        },
    }
    lines = [
        f"PASS model:compile out={out_path} candidate={mb.get('selected_candidate') or '-'} "
        f"base={str(mb.get('base_revision') or '')[:12]} target={str(mb.get('target_revision') or '')[:12]} "
        f"delta={str(mb.get('delta_digest') or '')[:12]} artifacts={str(artifacts_compiled).lower()}",
    ]
    return _model_output(0, payload, lines, as_json=as_json)


def _model_cmd_explore_plan(args: list[str], root_override: Path | None, *, as_json: bool = False) -> tuple[int, list[str], str]:
    change_arg = None
    intent_text = ""
    mode_arg = ""
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--intent":
            if idx + 1 >= len(args):
                return _model_error("explore-plan", "missing value for --intent", code="usage_error", as_json=as_json, rc=2)
            intent_text = args[idx + 1]
            idx += 2
        elif tok.startswith("--intent="):
            intent_text = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--mode":
            if idx + 1 >= len(args):
                return _model_error("explore-plan", "missing value for --mode", code="usage_error", as_json=as_json, rc=2)
            mode_arg = args[idx + 1].strip()
            idx += 2
        elif tok.startswith("--mode="):
            mode_arg = tok.split("=", 1)[1].strip()
            idx += 1
        elif tok.startswith("-"):
            return _model_error("explore-plan", f"unknown argument: {tok}", code="usage_error", as_json=as_json, rc=2)
        elif change_arg is None:
            change_arg = tok
            idx += 1
        else:
            return _model_error("explore-plan", f"unexpected positional argument: {tok}", code="usage_error", as_json=as_json, rc=2)

    explicit_intent = ""
    mode_override = ""
    if mode_arg:
        if mode_arg in discovery_engine.ENTRY_MODES:
            mode_override = mode_arg
        elif mode_arg in discovery_engine.ENTRY_INTENTS:
            explicit_intent = mode_arg
        else:
            return _model_error(
                "explore-plan",
                f"invalid --mode {mode_arg!r}; expected one of {discovery_engine.ENTRY_MODES} or {discovery_engine.ENTRY_INTENTS}",
                code="usage_error",
                as_json=as_json,
                rc=2,
            )

    if change_arg:
        cdir = Path(change_arg).resolve()
        repo = _infer_repo_root(cdir, str(root_override) if root_override else None)
    else:
        cdir = None
        repo = root_override if root_override is not None else Path.cwd().resolve()

    try:
        base_model = discovery_engine.load_model(repo, allow_empty=True, validate=False)
        if cdir is not None and _has_collab_state(cdir):
            collab_state = discovery_engine.load_collaboration_state(cdir)
        else:
            collab_state = discovery_engine.init_collaboration(
                base_model,
                change=cdir.name if cdir is not None else "",
                mode=mode_override or "rough_idea",
                request_text=intent_text,
                contributor="explore-plan",
            )
        intent_info = discovery_engine.classify_entry_intent(
            intent_text,
            base_model=base_model,
            explicit_intent=explicit_intent,
        )
        if mode_override:
            intent_info["recommended_mode"] = mode_override
        gaps = discovery_engine.rank_knowledge_gaps(base_model, collab_state)
    except Exception as exc:
        return _model_error("explore-plan", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)

    suggested_probes = [
        {
            "gap_id": g["gap_id"],
            "source": g["source"],
            "target_ids": g["target_ids"],
            "verifiability": g["verifiability"],
            "probe_action": f"dispatch research probe for {g['gap_id']}: {g['summary']}",
        }
        for g in gaps
        if g.get("route") == "SUBAGENT_MODEL_RESEARCH"
    ]
    human_only_gaps = [g["gap_id"] for g in gaps if g.get("route") == "HUMAN_DECISION_PROMPT"]
    anti_lazy_gate = (
        "仅高影响且不可通过代码/实验自证的缺口（HUMAN_DECISION_PROMPT）允许向人类发问；"
        "code_verifiable / experiment_verifiable 缺口必须先派研究探针实证。"
    )
    payload = {
        "ok": True,
        "command": "explore-plan",
        "root": str(repo),
        "change_dir": str(cdir) if cdir is not None else "",
        "intent": intent_info,
        "gaps": gaps,
        "suggested_probes": suggested_probes,
        "human_decision_gap_ids": human_only_gaps,
        "anti_lazy_question_gate": anti_lazy_gate,
    }
    lines = [
        f"EXPLORE_PLAN: intent={intent_info['intent']} mode={intent_info['recommended_mode']} "
        f"confidence={intent_info['confidence']} gaps={len(gaps)} probes={len(suggested_probes)}",
    ]
    for g in gaps[:20]:
        lines.append(
            f"  - [{g['score']}] {g['gap_id']} impact={g['decision_impact']} "
            f"verifiability={g['verifiability']} route={g['route']} :: {g['summary']}"
        )
    if suggested_probes:
        lines.append(f"SUGGESTED_PROBES: {len(suggested_probes)}")
    lines.append(f"ANTI_LAZY_QUESTION_GATE: {anti_lazy_gate}")
    return _model_output(0, payload, lines, as_json=as_json)


def _model_cmd_feedback_resolve(args: list[str], root_override: Path | None, *, as_json: bool = False) -> tuple[int, list[str], str]:
    change_arg = None
    feedback_id = ""
    status = ""
    note = ""
    contributor = "agent"
    linked_ref = ""
    resolved_in_rev = ""
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--feedback-id":
            if idx + 1 >= len(args):
                return _model_error("feedback-resolve", "missing value for --feedback-id", code="usage_error", as_json=as_json, rc=2)
            feedback_id = args[idx + 1]
            idx += 2
        elif tok.startswith("--feedback-id="):
            feedback_id = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--status":
            if idx + 1 >= len(args):
                return _model_error("feedback-resolve", "missing value for --status", code="usage_error", as_json=as_json, rc=2)
            status = args[idx + 1]
            idx += 2
        elif tok.startswith("--status="):
            status = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--note":
            if idx + 1 >= len(args):
                return _model_error("feedback-resolve", "missing value for --note", code="usage_error", as_json=as_json, rc=2)
            note = args[idx + 1]
            idx += 2
        elif tok.startswith("--note="):
            note = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--contributor":
            if idx + 1 >= len(args):
                return _model_error("feedback-resolve", "missing value for --contributor", code="usage_error", as_json=as_json, rc=2)
            contributor = args[idx + 1]
            idx += 2
        elif tok.startswith("--contributor="):
            contributor = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--linked-ref":
            if idx + 1 >= len(args):
                return _model_error("feedback-resolve", "missing value for --linked-ref", code="usage_error", as_json=as_json, rc=2)
            linked_ref = args[idx + 1]
            idx += 2
        elif tok.startswith("--linked-ref="):
            linked_ref = tok.split("=", 1)[1]
            idx += 1
        elif tok == "--resolved-in-revision":
            if idx + 1 >= len(args):
                return _model_error("feedback-resolve", "missing value for --resolved-in-revision", code="usage_error", as_json=as_json, rc=2)
            resolved_in_rev = args[idx + 1]
            idx += 2
        elif tok.startswith("--resolved-in-revision="):
            resolved_in_rev = tok.split("=", 1)[1]
            idx += 1
        elif tok.startswith("-"):
            return _model_error("feedback-resolve", f"unknown argument: {tok}", code="usage_error", as_json=as_json, rc=2)
        elif change_arg is None:
            change_arg = tok
            idx += 1
        else:
            return _model_error("feedback-resolve", f"unexpected positional argument: {tok}", code="usage_error", as_json=as_json, rc=2)

    if not change_arg or not feedback_id or not status:
        return _model_error(
            "feedback-resolve",
            "usage: osmp.py model feedback-resolve <change-dir> --feedback-id <id> --status <status> [--note <text>] [--contributor <name>]",
            code="usage_error",
            as_json=as_json,
            rc=2,
        )

    cdir = Path(change_arg).resolve()
    _ = _infer_repo_root(cdir, str(root_override) if root_override else None)
    if not _has_collab_state(cdir):
        return _model_error("feedback-resolve", f"collaboration state not found under {cdir}", code="NOT_FOUND", as_json=as_json, rc=1)
    try:
        collab_state = discovery_engine.load_collaboration_state(cdir)
        entry = discovery_engine.resolve_review_feedback(
            collab_state,
            feedback_id,
            status=status,
            note=note,
            contributor=contributor,
            linked_ref=linked_ref,
            resolved_in_revision=resolved_in_rev,
        )
        state_paths = discovery_engine.save_collaboration_state(cdir, collab_state)
    except discovery_engine.CollaborationError as exc:
        return _model_error("feedback-resolve", str(exc), code=exc.code, as_json=as_json, rc=1)
    except Exception as exc:
        return _model_error("feedback-resolve", str(exc), code=type(exc).__name__, as_json=as_json, rc=1)

    payload = {
        "ok": True,
        "command": "feedback-resolve",
        "change_dir": str(cdir),
        "feedback": entry,
        "state_paths": {k: str(v) for k, v in state_paths.items()},
    }
    lines = [
        f"PASS model:feedback-resolve id={entry.get('feedback_id', feedback_id)} "
        f"status={entry.get('lifecycle_status', status)} by={entry.get('resolved_by', contributor)}",
    ]
    return _model_output(0, payload, lines, as_json=as_json)


def cmd_amend_leaves(change_dir, plan_path=None, repo_root=None) -> tuple[int, list[str], str]:
    """模块内叶级修订免重签刷新锁，并在成功后自动刷新编译产物与 LOGICAL_PLAN.html。"""
    cdir = Path(change_dir).resolve()
    repo = _infer_repo_root(cdir, repo_root)
    rc, lines = ephemeral_engine.amend_leaves_v3(
        cdir,
        candidate_plan_or_path=plan_path,
        repo_root=repo,
    )
    if rc == 0:
        try:
            plan_compile.compile_change(str(cdir), repo_root=str(repo))
        except Exception as exc:
            lines.append(f"WARN osmp:compile刷新跳过: {exc}")
        _safe_render_html(cdir)
    out = _format_with_diagnosis(["AMEND_LEAVES: OK" if rc == 0 else "AMEND_LEAVES: REJECTED"], lines)
    return rc, lines, out


_MODEL_VALUE_FLAGS = frozenset({
    "--from-plan", "--project", "--unknown-scope", "--contributor",
    "--kind", "--domain", "--text",
    "--scan-dir",
    "--out", "--mode", "--change-dir", "--candidate", "--focus",
    "--against",
    "--quote", "--content", "--target", "--dep",
    "--topic", "--question", "--blocks-decision",
    "--max-steps", "--max-seconds", "--max-items", "--counter-hypothesis",
    "--id", "--steps", "--seconds", "--items",
    "--claim", "--evidence", "--finding", "--conclusion",
    "--resolution", "--note", "--target-updates",
    "--reason", "--outcome",
    "--why", "--intent", "--feedback-id", "--status", "--linked-ref", "--resolved-in-revision",
    "--host", "--port",
})


def _has_standalone_help_flag(args: list[str]) -> bool:
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--":
            return False
        if tok in ("-h", "--help"):
            return True
        if tok in _MODEL_VALUE_FLAGS:
            idx += 2
            continue
        idx += 1
    return False


def cmd_model(argv: list[str]) -> tuple[int, list[str], str]:
    """统一模型命令入口，涵盖建模初始化、检查、查询、漂移、渲染、预览、比较、协作、研究、恢复与审阅服务。"""
    if not argv:
        return 2, [_MODEL_USAGE], _MODEL_USAGE + "\n"
    if argv[0] in ("-h", "--help"):
        return 0, [_MODEL_USAGE], _MODEL_USAGE + "\n"

    rest, root_override, as_json, err = _extract_model_common_flags(list(argv))
    if err is not None:
        return _model_error("model", err, code="usage_error", as_json=as_json, rc=2)
    if not rest:
        return 2, [_MODEL_USAGE], _MODEL_USAGE + "\n"
    if rest[0] in ("-h", "--help") or _has_standalone_help_flag(rest[1:]):
        return 0, [_MODEL_USAGE], _MODEL_USAGE + "\n"

    subcmd = rest[0]
    sub_args = rest[1:]
    root = root_override if root_override is not None else Path.cwd().resolve()

    if subcmd == "init":
        return _model_cmd_init(sub_args, root, as_json=as_json)
    if subcmd == "status":
        return _model_cmd_status(sub_args, root, as_json=as_json)
    if subcmd == "validate":
        return _model_cmd_validate(sub_args, root, as_json=as_json)
    if subcmd == "inspect":
        return _model_cmd_inspect(sub_args, root, as_json=as_json)
    if subcmd == "drift":
        return _model_cmd_drift(sub_args, root, as_json=as_json)
    if subcmd == "render":
        return _model_cmd_render(sub_args, root, as_json=as_json)
    if subcmd == "preview":
        return _model_cmd_preview(sub_args, root_override, as_json=as_json)
    if subcmd == "diff":
        return _model_cmd_diff(sub_args, root_override, as_json=as_json)
    if subcmd == "contribute":
        return _model_cmd_contribute(sub_args, root_override, as_json=as_json)
    if subcmd == "research":
        return _model_cmd_research(sub_args, root_override, as_json=as_json)
    if subcmd == "compile":
        return _model_cmd_compile(sub_args, root_override, as_json=as_json)
    if subcmd == "explore-plan":
        return _model_cmd_explore_plan(sub_args, root_override, as_json=as_json)
    if subcmd == "feedback-resolve":
        return _model_cmd_feedback_resolve(sub_args, root_override, as_json=as_json)
    if subcmd == "recover":
        return _model_cmd_recover(sub_args, root, as_json=as_json)
    if subcmd == "review":
        return _model_cmd_review(sub_args, root_override)

    return _model_error("model", f"unknown model subcommand: {subcmd}", code="usage_error", as_json=as_json, rc=2, extra={"usage": _MODEL_USAGE})


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args and args[0] == "model":
        rc, _lines, out = cmd_model(args[1:])
        stream = sys.stderr if rc == 2 and not out.lstrip().startswith("{") else sys.stdout
        if out:
            stream.write(out)
        return rc
    if args and args[0] == "doctor":
        repo = None
        idx = 1
        while idx < len(args):
            tok = args[idx]
            if tok in ("--repo", "--repo-root"):
                if idx + 1 >= len(args):
                    print("usage: osmp.py doctor [--repo DIR]", file=sys.stderr)
                    return 2
                repo = args[idx + 1]
                idx += 2
            else:
                print("usage: osmp.py doctor [--repo DIR]", file=sys.stderr)
                return 2
        rc, _lines, out = cmd_doctor(repo_root=repo)
        sys.stdout.write(out)
        return rc

    valid_subcmds = (
        "doctor", "model", "probe", "step", "sign", "feedback", "done", "reopen", "amend-leaves", "check-harness",
        "synth", "rule", "fold", "compile", "view", "status", "review",
    )
    if len(args) < 2 or args[0] not in valid_subcmds:
        print(
            "usage: osmp.py <doctor|model|probe|step|sign|feedback|done|reopen|amend-leaves|check-harness|synth|rule|fold|compile|view|status|review> [change-dir] "
            "[--v3] [--reset-fuse] [--sha256 HEX] [--ack HEX] [--order WO] [--cascade] [--plan PATH] "
            "[--pilot [N]] [--screen] [--full-mutants] [--bootstrap-model] [--time-budget SEC] "
            "[--feedback-json JSON] [--rulings-json JSON | --rulings-file PATH] [--repo DIR] "
            "[--host HOST] [--port PORT] [--no-browser] [--once]"
        )
        return 2

    subcmd, change_dir = args[0], args[1]
    repo = None
    for repo_flag in ("--repo", "--repo-root"):
        if repo_flag in args:
            at = args.index(repo_flag)
            if at + 1 >= len(args):
                return 2
            repo = args[at + 1]
            break

    if subcmd == "probe":
        rc, lines, out = ephemeral_engine.cmd_probe(change_dir, repo_root=repo)
        sys.stdout.write(_render_v3_cli_output(rc, lines, out))
        return rc

    if subcmd == "feedback":
        if "--feedback-json" not in args:
            print("usage: osmp.py feedback <change-dir> --feedback-json <JSON> [--repo DIR]", file=sys.stderr)
            return 2
        at = args.index("--feedback-json")
        if at + 1 >= len(args):
            print("usage: osmp.py feedback <change-dir> --feedback-json <JSON> [--repo DIR]", file=sys.stderr)
            return 2
        try:
            parsed_fb = json.loads(args[at + 1])
        except ValueError as exc:
            print(f"invalid --feedback-json: {exc}", file=sys.stderr)
            return 2
        rc, lines, out = cmd_feedback(change_dir, parsed_fb, repo_root=repo)
        sys.stdout.write(_render_v3_cli_output(rc, lines, out))
        return rc

    if subcmd == "synth":
        pilot_count = None
        screen = False
        full_mutants = False
        time_budget_sec = None
        idx = 2
        while idx < len(args):
            tok = args[idx]
            if tok in ("--repo", "--repo-root"):
                idx += 2
                continue
            if tok == "--screen":
                screen = True
                idx += 1
                continue
            if tok == "--full-mutants":
                full_mutants = True
                idx += 1
                continue
            if tok == "--pilot":
                if idx + 1 < len(args) and not args[idx + 1].startswith("-"):
                    try:
                        pilot_count = int(args[idx + 1])
                    except ValueError:
                        print("usage: osmp.py synth <change-dir> [--pilot [N]] [--screen] [--full-mutants] [--time-budget SEC] [--repo DIR]", file=sys.stderr)
                        return 2
                    if pilot_count <= 0:
                        print("invalid --pilot count: must be > 0", file=sys.stderr)
                        return 2
                    idx += 2
                else:
                    pilot_count = ephemeral_engine.DEFAULT_SYNTH_PILOT_SIZE
                    idx += 1
                continue
            if tok.startswith("--pilot="):
                raw_p = tok.split("=", 1)[1].strip()
                try:
                    pilot_count = int(raw_p)
                except ValueError:
                    print("usage: osmp.py synth <change-dir> [--pilot [N]] [--screen] [--full-mutants] [--time-budget SEC] [--repo DIR]", file=sys.stderr)
                    return 2
                if pilot_count <= 0:
                    print("invalid --pilot count: must be > 0", file=sys.stderr)
                    return 2
                idx += 1
                continue
            if tok == "--time-budget":
                if idx + 1 >= len(args):
                    print("usage: osmp.py synth <change-dir> [--pilot [N]] [--screen] [--full-mutants] [--time-budget SEC] [--repo DIR]", file=sys.stderr)
                    return 2
                try:
                    time_budget_sec = float(args[idx + 1])
                except ValueError:
                    print("invalid --time-budget: must be a positive number of seconds", file=sys.stderr)
                    return 2
                if not math.isfinite(time_budget_sec) or time_budget_sec <= 0:
                    print("invalid --time-budget: must be > 0", file=sys.stderr)
                    return 2
                idx += 2
                continue
            if tok.startswith("--time-budget="):
                raw_b = tok.split("=", 1)[1].strip()
                try:
                    time_budget_sec = float(raw_b)
                except ValueError:
                    print("invalid --time-budget: must be a positive number of seconds", file=sys.stderr)
                    return 2
                if not math.isfinite(time_budget_sec) or time_budget_sec <= 0:
                    print("invalid --time-budget: must be > 0", file=sys.stderr)
                    return 2
                idx += 1
                continue
            print(f"unknown argument for synth: {tok}", file=sys.stderr)
            return 2
        rc, lines, out = ephemeral_engine.cmd_synth(
            change_dir,
            repo_root=repo,
            pilot_count=pilot_count,
            time_budget_sec=time_budget_sec,
            screen=screen,
            full_mutants=full_mutants,
        )
        sys.stdout.write(_render_v3_cli_output(rc, lines, out))
        return rc

    if subcmd == "rule":
        parsed_rulings = None
        if "--rulings-json" in args:
            at = args.index("--rulings-json")
            if at + 1 >= len(args):
                print("usage: osmp.py rule <change-dir> (--rulings-json <JSON> | --rulings-file <PATH>)", file=sys.stderr)
                return 2
            try:
                parsed_rulings = json.loads(args[at + 1])
            except ValueError as exc:
                print(f"invalid --rulings-json: {exc}", file=sys.stderr)
                return 2
        elif "--rulings-file" in args:
            at = args.index("--rulings-file")
            if at + 1 >= len(args):
                print("usage: osmp.py rule <change-dir> (--rulings-json <JSON> | --rulings-file <PATH>)", file=sys.stderr)
                return 2
            rpath = Path(args[at + 1])
            if not rpath.is_file():
                print(f"rulings file not found: {rpath}", file=sys.stderr)
                return 2
            try:
                parsed_rulings = json.loads(rpath.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                print(f"invalid --rulings-file: {exc}", file=sys.stderr)
                return 2
        else:
            print("usage: osmp.py rule <change-dir> (--rulings-json <JSON> | --rulings-file <PATH>)", file=sys.stderr)
            return 2
        rc, lines, out = ephemeral_engine.cmd_rule(change_dir, parsed_rulings, repo_root=repo)
        sys.stdout.write(_render_v3_cli_output(rc, lines, out))
        return rc

    if subcmd == "fold":
        bootstrap_model = False
        idx = 2
        while idx < len(args):
            tok = args[idx]
            if tok in ("--repo", "--repo-root"):
                idx += 2
                continue
            if tok == "--bootstrap-model":
                bootstrap_model = True
                idx += 1
                continue
            print(f"unknown argument for fold: {tok}", file=sys.stderr)
            return 2
        rc, lines, out = ephemeral_engine.cmd_fold(change_dir, repo_root=repo, bootstrap_model=bootstrap_model)
        sys.stdout.write(_render_v3_cli_output(rc, lines, out))
        return rc

    if subcmd == "amend-leaves":
        plan_path = None
        idx = 2
        while idx < len(args):
            tok = args[idx]
            if tok in ("--repo", "--repo-root"):
                idx += 2
                continue
            if tok == "--plan":
                if idx + 1 >= len(args):
                    print("usage: osmp.py amend-leaves <change-dir> [--plan <candidate_plan.json>] [--repo DIR]", file=sys.stderr)
                    return 2
                plan_path = args[idx + 1]
                idx += 2
                continue
            if tok.startswith("--plan="):
                plan_path = tok.split("=", 1)[1]
                idx += 1
                continue
            print(f"unknown argument for amend-leaves: {tok}", file=sys.stderr)
            return 2
        rc, lines, out = cmd_amend_leaves(change_dir, plan_path=plan_path, repo_root=repo)
        sys.stdout.write(out)
        return rc

    if subcmd in ("step", "status"):
        force_v3 = "--v3" in args
        if "--reset-fuse" in args:
            ephemeral_engine.reset_fuse(Path(change_dir).resolve())
        rc, _, out = cmd_step(change_dir, repo_root=repo, force_v3=force_v3)
        sys.stdout.write(out)
        return rc

    if subcmd == "review":
        host = "127.0.0.1"
        if "--host" in args:
            at = args.index("--host")
            if at + 1 >= len(args):
                return 2
            host = args[at + 1]
        port = 0
        if "--port" in args:
            at = args.index("--port")
            if at + 1 >= len(args):
                return 2
            try:
                port = int(args[at + 1])
            except ValueError:
                print(f"invalid --port: {args[at + 1]}", file=sys.stderr)
                return 2
        open_browser = "--no-browser" not in args
        once = "--once" in args
        try:
            rc, _, _ = cmd_review_server(
                change_dir,
                repo_root=repo,
                host=host,
                port=port,
                open_browser=open_browser,
                once=once,
            )
            return rc
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2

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

    if subcmd == "reopen":
        order_ids = []
        cascade = False
        idx = 2
        while idx < len(args):
            tok = args[idx]
            if tok in ("--repo", "--repo-root"):
                idx += 2
                continue
            if tok == "--order":
                if idx + 1 >= len(args):
                    print("usage: osmp.py reopen <change-dir> --order <WO-id> [--order <WO-id2> ...] [--cascade] [--repo DIR]", file=sys.stderr)
                    return 2
                order_ids.append(args[idx + 1])
                idx += 2
                continue
            if tok.startswith("--order="):
                val = tok.split("=", 1)[1].strip()
                if val:
                    order_ids.append(val)
                idx += 1
                continue
            if tok == "--cascade":
                cascade = True
                idx += 1
                continue
            print(f"unknown argument for reopen: {tok}", file=sys.stderr)
            return 2
        if not order_ids:
            print("usage: osmp.py reopen <change-dir> --order <WO-id> [--order <WO-id2> ...] [--cascade] [--repo DIR]", file=sys.stderr)
            return 2
        rc, lines, out = ephemeral_engine.cmd_reopen(change_dir, order_ids, cascade=cascade, repo_root=repo)
        sys.stdout.write(_render_v3_cli_output(rc, lines, out))
        return rc

    if subcmd == "check-harness":
        rc, lines, out = ephemeral_engine.cmd_check_harness(change_dir, repo_root=repo)
        sys.stdout.write(_render_v3_cli_output(rc, lines, out))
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
