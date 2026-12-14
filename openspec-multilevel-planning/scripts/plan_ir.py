#!/usr/bin/env python3
"""结构化计划真源解析与规划期静态校验（⚙ plan_ir）。

支持 plan.json 零外部硬依赖解析与 plan.yaml 透明归一化，机判顶层结构、
症状三件与禁被测 mock 锚、叶级症状溯源、三锚一致与非测试消费者锚、
契约表合法性及展开后叶级依赖图无环 DAG，并提供确定性语义哈希。
"""
import argparse
import ast
import copy
import hashlib
import json
import os
import re
import shlex
import sys
from pathlib import Path, PurePosixPath

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from verdict import fail, ok  # noqa: E402

_TOP_STR_KEYS = ("change", "why")
_TOP_DICT_KEYS = ("symptom", "architecture")
_TOP_LIST_KEYS = ("adrs", "contracts", "domains")
_VALID_OPS = frozenset({"add", "modify", "remove", "keep"})
_VALID_OWNERSHIP_KINDS = frozenset({"authority", "projection"})
_CONTRACT_DEFAULTS = (
    ("witness", "test"),
    ("leaf", "-"),
    ("test", "-"),
    ("command", "-"),
    ("red_log", "-"),
    ("mutation", "-"),
    ("require", "-"),
    ("forbid", "-"),
)
_MOCK_IDENT_NAMES = frozenset({"MagicMock", "patch", "monkeypatch"})
_MOCK_ATTR_NAMES = frozenset({"mock", "MagicMock", "patch", "monkeypatch"})
_MOCK_REGEX = re.compile(r"\b(unittest\.mock|MagicMock|monkeypatch|patch|mock)\b")
_TEST_FILE_EXTS = ("_test.py", "_test.go", ".spec.ts", ".test.ts")


def _is_nonempty_str(val) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _is_nonempty_str_list(val) -> bool:
    return isinstance(val, list) and len(val) > 0 and all(_is_nonempty_str(x) for x in val)


def _norm_list_field(obj: dict, key: str) -> None:
    if key in obj and obj[key] is None:
        obj[key] = []


def normalize_plan(raw: dict) -> dict:
    """补齐计划结构中的可选默认值并保持原有列表业务顺序，不修改入参。"""
    if not isinstance(raw, dict):
        raise ValueError("计划根对象必须为 dict")
    plan = copy.deepcopy(raw)

    adrs = plan.get("adrs")
    if isinstance(adrs, list):
        for adr in adrs:
            if isinstance(adr, dict):
                _norm_list_field(adr, "rejected_alternatives")
                _norm_list_field(adr, "leaves")

    arch = plan.get("architecture")
    if isinstance(arch, dict):
        for key in ("modules", "edges", "forbidden_edges", "state_ownership"):
            if arch.get(key) is None and (key in arch or key in ("edges", "forbidden_edges")):
                arch[key] = []
        modules = arch.get("modules")
        if isinstance(modules, list):
            for mod in modules:
                if not isinstance(mod, dict):
                    continue
                _norm_list_field(mod, "leaves")
                _norm_list_field(mod, "ports")
                if isinstance(mod.get("ports"), list):
                    for port in mod["ports"]:
                        if isinstance(port, dict):
                            _norm_list_field(port, "leaves")
        for col in ("edges", "state_ownership"):
            items = arch.get(col)
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        _norm_list_field(item, "leaves")

    core_logic = plan.get("core_logic")
    if isinstance(core_logic, dict):
        if core_logic.get("sequences") is None:
            core_logic["sequences"] = []
        if core_logic.get("state_machines") is None:
            core_logic["state_machines"] = []
        seqs = core_logic.get("sequences")
        if isinstance(seqs, list):
            for seq in seqs:
                if not isinstance(seq, dict):
                    continue
                _norm_list_field(seq, "shared_prefix")
                _norm_list_field(seq, "shared_suffix")
                _norm_list_field(seq, "leaves")
        sms = core_logic.get("state_machines")
        if isinstance(sms, list):
            for sm in sms:
                if not isinstance(sm, dict):
                    continue
                trs = sm.get("transitions")
                if isinstance(trs, list):
                    for tr in trs:
                        if isinstance(tr, dict):
                            _norm_list_field(tr, "leaves")

    contracts = plan.get("contracts")
    if isinstance(contracts, list):
        for item in contracts:
            if isinstance(item, dict):
                for key, default in _CONTRACT_DEFAULTS:
                    item.setdefault(key, default)

    domains = plan.get("domains")
    if isinstance(domains, list):
        for dom in domains:
            if not isinstance(dom, dict):
                continue
            if dom.get("depends_on") is None:
                dom["depends_on"] = []
            leaves = dom.get("leaves")
            if leaves is None:
                dom["leaves"] = []
                leaves = dom["leaves"]
            if isinstance(leaves, list):
                for leaf in leaves:
                    if not isinstance(leaf, dict):
                        continue
                    if leaf.get("depends_on") is None:
                        leaf["depends_on"] = []
                    anchors = leaf.get("anchors")
                    if isinstance(anchors, dict):
                        if anchors.get("pos") is None:
                            anchors["pos"] = []
                        if anchors.get("neg") is None:
                            anchors["neg"] = []

    f_gates = plan.get("f_gates")
    if f_gates is None or "f_gates" not in plan:
        plan["f_gates"] = {"allowed_roots": []}
    elif isinstance(f_gates, dict):
        f_gates.setdefault("allowed_roots", [])

    return plan


def _load_json_file(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"plan JSON 根对象必须为 dict: {path}")
    return data


def _load_yaml_file(path: Path) -> dict:
    try:
        import yaml  # 延迟导入，保证 plan.json 路径零外部硬依赖
    except ImportError as exc:
        raise ImportError("plan:yaml缺依赖：缺少 PyYAML，无法解析 YAML 计划文件") from exc
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"plan YAML 根对象必须为 dict: {path}")
    return data


def load_plan(change_or_file) -> dict:
    """加载变更目录或计划文件（.json / .yaml / .yml），并校验双写一致性。"""
    target = Path(change_or_file)
    if target.is_dir():
        json_path = target / "plan.json"
        yaml_path = target / "plan.yaml"
        if not yaml_path.is_file() and (target / "plan.yml").is_file():
            yaml_path = target / "plan.yml"
        has_json = json_path.is_file()
        has_yaml = yaml_path.is_file()
        if not has_json and not has_yaml:
            raise FileNotFoundError(f"未找到 plan.json 或 plan.yaml: {target}")
        if has_json and has_yaml:
            norm_json = normalize_plan(_load_json_file(json_path))
            norm_yaml = normalize_plan(_load_yaml_file(yaml_path))
            if norm_json != norm_yaml:
                raise ValueError("plan.json 与 plan.yaml 语义不一致")
            return norm_json
        if has_json:
            return normalize_plan(_load_json_file(json_path))
        return normalize_plan(_load_yaml_file(yaml_path))

    if target.is_file():
        suffix = target.suffix.lower()
        if suffix == ".json":
            return normalize_plan(_load_json_file(target))
        if suffix in (".yaml", ".yml"):
            return normalize_plan(_load_yaml_file(target))
        raise ValueError(f"不支持的计划文件后缀: {target}")

    raise FileNotFoundError(f"计划路径不存在: {target}")


def semantic_hash(plan: dict) -> str:
    """对规范化后的锁定契约面计算确定性 UTF-8 SHA-256 hex。"""
    norm = normalize_plan(plan)
    domains = []
    for dom in norm.get("domains") or []:
        if not isinstance(dom, dict):
            continue
        leaves = []
        for leaf in dom.get("leaves") or []:
            if not isinstance(leaf, dict):
                continue
            leaves.append({
                "id": leaf.get("id"),
                "goal": leaf.get("goal"),
                "symptom_ids": leaf.get("symptom_ids"),
                "depends_on": leaf.get("depends_on", []),
                "touches": leaf.get("touches"),
                "verify": leaf.get("verify"),
                "anchors": leaf.get("anchors"),
            })
        domains.append({
            "id": dom.get("id"),
            "milestone": dom.get("milestone"),
            "responsibility": dom.get("responsibility"),
            "depends_on": dom.get("depends_on", []),
            "interface": dom.get("interface"),
            "forbidden": dom.get("forbidden"),
            "capability": dom.get("capability"),
            "leaves": leaves,
        })
    locked = {
        "change": norm.get("change"),
        "why": norm.get("why"),
        "symptom": norm.get("symptom"),
        "adrs": norm.get("adrs"),
        "architecture": norm.get("architecture"),
        "core_logic": norm.get("core_logic"),
        "contracts": norm.get("contracts"),
        "f_gates": norm.get("f_gates"),
        "domains": domains,
    }
    encoded = json.dumps(locked, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


_OP_LABELS = {
    "add": "新增",
    "modify": "调整",
    "remove": "移除",
    "keep": "保留",
}
_EQUIV_LABELS = {
    "behavioral_change": "行为有预期变更",
    "observational_equivalent": "外部可观测行为保持等价",
}


def _clean_text(val) -> str:
    if isinstance(val, str):
        stripped = val.strip()
        if stripped and stripped != "-":
            return stripped
    return ""


def _collect_unit_leaves(checkpoints: list[dict]) -> list[str]:
    leaves: list[str] = []
    seen: set[str] = set()
    for cp in checkpoints:
        for lf in cp.get("leaves") or []:
            if _is_nonempty_str(lf) and lf not in seen:
                seen.add(lf)
                leaves.append(lf)
    return leaves if leaves else ["-"]


def _format_leaves_hint(leaves: list[str]) -> str:
    if leaves == ["-"]:
        return "未绑定具体叶任务"
    return f"承载叶范围：{', '.join(leaves)}"


def derive_review_units(plan: dict) -> list[dict]:
    """按 ADR、架构与状态主权、时序分叉、状态机四类图表认知决策单元确定性导出原位审阅清单。"""
    norm = normalize_plan(plan)
    units: list[dict] = []

    for adr_idx, adr in enumerate(norm.get("adrs") or []):
        if not isinstance(adr, dict):
            continue
        raw_adr_id = adr.get("id", "")
        adr_id = str(raw_adr_id) if _is_nonempty_str(raw_adr_id) else f"adr-{adr_idx}"
        unit_id = f"unit:adr:{adr_id}"
        high_risk = bool(adr.get("high_risk"))
        risk_prefix = "高风险架构决策" if high_risk else "架构决策"
        cp_title = f"{risk_prefix} {raw_adr_id}：{adr.get('title', '')}".strip()
        cp = {
            "id": f"adr:{raw_adr_id}",
            "unit_id": unit_id,
            "category": "adr",
            "high_risk": high_risk,
            "title": cp_title,
            "detail": f"采纳方案：{adr.get('decision', '')}（权衡取舍：{adr.get('tradeoff', '')}）",
            "leaves": list(adr.get("leaves") or []),
        }
        unit_cps = [cp]
        unit_leaves = _collect_unit_leaves(unit_cps)
        rej_count = len([a for a in (adr.get("rejected_alternatives") or []) if isinstance(a, dict)])
        risk_hint = "属高风险全局设计取舍" if high_risk else "属常规设计取舍"
        units.append({
            "unit_id": unit_id,
            "kind": "adr",
            "view_id": "view-review",
            "target_id": f"adr-{adr_id}",
            "title": cp_title,
            "impact_hint": f"{risk_hint}，已对比排除 {rej_count} 项备选路径，{_format_leaves_hint(unit_leaves)}。",
            "high_risk": high_risk,
            "checkpoint_ids": [cp["id"]],
            "checkpoints": unit_cps,
            "leaves": unit_leaves,
        })

    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    arch_unit_id = "unit:architecture:diff"
    arch_cps: list[dict] = []
    n_state = 0
    n_port = 0
    n_breaking = 0
    n_edge = 0

    for st in arch.get("state_ownership") or []:
        if not isinstance(st, dict) or st.get("op") == "keep":
            continue
        n_state += 1
        op_zh = _OP_LABELS.get(str(st.get("op") or ""), str(st.get("op") or "变更"))
        kind = st.get("kind")
        owner = _clean_text(st.get("owner_module")) or "对应模块"
        carrier = _clean_text(st.get("carrier")) or "状态载体"
        if kind == "authority":
            st_title = f"{op_zh}权威真源状态「{st.get('id', '')}」（载体：{carrier}）"
            st_detail = f"由模块 {owner} 独占维护该权威真源状态，不从其他上游状态派生。"
        elif kind == "projection":
            derived = _clean_text(st.get("derived_from")) or "上游权威状态"
            invalidated = _clean_text(st.get("invalidated_by")) or "上游状态变化时"
            rebuilt = _clean_text(st.get("rebuilt_by")) or "按需重算"
            st_title = f"{op_zh}派生投影状态「{st.get('id', '')}」（载体：{carrier}）"
            st_detail = f"由模块 {owner} 承载，自 {derived} 单向派生；当 {invalidated} 时失效，通过 {rebuilt} 重建。"
        else:
            st_title = f"{op_zh}状态归属「{st.get('id', '')}」（载体：{carrier}）"
            st_detail = f"由模块 {owner} 负责维护该状态。"
        arch_cps.append({
            "id": f"state_ownership:{st.get('id', '')}",
            "unit_id": arch_unit_id,
            "category": "state_ownership",
            "title": st_title,
            "detail": st_detail,
            "leaves": list(st.get("leaves") or []),
        })

    for mod in arch.get("modules") or []:
        if not isinstance(mod, dict):
            continue
        for port in mod.get("ports") or []:
            if not isinstance(port, dict):
                continue
            if not port.get("breaking") and port.get("op") == "keep":
                continue
            n_port += 1
            is_breaking = bool(port.get("breaking"))
            if is_breaking:
                n_breaking += 1
            op_zh = _OP_LABELS.get(str(port.get("op") or ""), str(port.get("op") or "变更"))
            port_nature = "破坏性接口端口" if is_breaking else "模块接口端口"
            syms = "、".join(str(s) for s in (port.get("symbols") or []) if _is_nonempty_str(s)) or "无"
            sig = _clean_text(port.get("signature")) or "未声明接口形式"
            arch_cps.append({
                "id": f"breaking_port:{mod.get('id', '')}.{port.get('name', '')}",
                "unit_id": arch_unit_id,
                "category": "breaking_port",
                "breaking": is_breaking,
                "title": f"{op_zh}{port_nature} {mod.get('id', '')}.{port.get('name', '')}",
                "detail": f"公开符号为 {syms}，接口形式：{sig}。",
                "leaves": list(port.get("leaves") or []),
            })

    for edge in arch.get("edges") or []:
        if not isinstance(edge, dict) or edge.get("op") == "keep":
            continue
        n_edge += 1
        op_zh = _OP_LABELS.get(str(edge.get("op") or ""), str(edge.get("op") or "变更"))
        reason = _clean_text(edge.get("reason")) or "调整跨模块调用边界"
        arch_cps.append({
            "id": f"arch_edge:{edge.get('from', '')}->{edge.get('to', '')}:{edge.get('contract', '')}",
            "unit_id": arch_unit_id,
            "category": "arch_edge",
            "title": f"{op_zh}跨模块依赖：{edge.get('from', '')} 调用 {edge.get('to', '')}（经端口 {edge.get('contract', '')}）",
            "detail": f"调用理由与边界说明：{reason}。",
            "leaves": list(edge.get("leaves") or []),
        })

    if arch_cps:
        arch_high_risk = any(bool(cp.get("breaking")) for cp in arch_cps)
        arch_leaves = _collect_unit_leaves(arch_cps)
        summary_parts = []
        if n_state:
            summary_parts.append(f"{n_state} 项状态主权变更")
        if n_port:
            brk_clause = f"（含 {n_breaking} 项破坏性端口）" if n_breaking else ""
            summary_parts.append(f"{n_port} 项端口契约变更{brk_clause}")
        if n_edge:
            summary_parts.append(f"{n_edge} 条跨模块依赖边调整")
        risk_clause = (
            "含破坏性接口调整，需核对调用方兼容"
            if arch_high_risk
            else "无破坏性接口签名变更，需核对模块边界与状态派生流向"
        )
        units.append({
            "unit_id": arch_unit_id,
            "kind": "architecture",
            "view_id": "view-architecture",
            "target_id": "arch-svg",
            "title": "架构拓扑、端口契约与状态主权增量图",
            "impact_hint": f"汇总 {'、'.join(summary_parts)}；{risk_clause}，{_format_leaves_hint(arch_leaves)}。",
            "high_risk": arch_high_risk,
            "checkpoint_ids": [cp["id"] for cp in arch_cps],
            "checkpoints": arch_cps,
            "leaves": arch_leaves,
        })

    core_logic = norm.get("core_logic") if isinstance(norm.get("core_logic"), dict) else {}
    for seq_idx, seq in enumerate(core_logic.get("sequences") or []):
        if not isinstance(seq, dict):
            continue
        raw_seq_id = seq.get("id", "")
        seq_id = str(raw_seq_id) if _is_nonempty_str(raw_seq_id) else f"seq-{seq_idx}"
        seq_unit_id = f"unit:sequence:{seq_id}"
        fork = seq.get("fork") if isinstance(seq.get("fork"), dict) else {}
        div_pt = _clean_text(fork.get("divergence_point")) or "关键控制流分叉处"
        g_before = _clean_text(fork.get("guard_before")) or "既有分支"
        g_after = _clean_text(fork.get("guard_after")) or "新分支"
        eq_raw = _clean_text(fork.get("equivalence"))
        eq_clause = f"（{_EQUIV_LABELS.get(eq_raw, eq_raw)}）" if eq_raw else ""
        seq_cp = {
            "id": f"sequence_fork:{raw_seq_id}",
            "unit_id": seq_unit_id,
            "category": "sequence_fork",
            "title": f"时序控制流分叉 {raw_seq_id}：{seq.get('title', '')}".strip(),
            "detail": f"围绕「{div_pt}」，由变更前「{g_before}」切换为变更后「{g_after}」{eq_clause}。",
            "leaves": list(seq.get("leaves") or []),
        }
        seq_cps = [seq_cp]
        seq_leaves = _collect_unit_leaves(seq_cps)
        participants = [str(p) for p in (seq.get("participants") or []) if _is_nonempty_str(p)]
        part_clause = f"跨越 {'、'.join(participants)} 等参与者，" if participants else ""
        units.append({
            "unit_id": seq_unit_id,
            "kind": "sequence",
            "view_id": "view-logic",
            "target_id": f"seq-{seq_id}",
            "title": f"时序分叉图 {seq_id}：{seq.get('title', '')}".strip(),
            "impact_hint": f"{part_clause}在「{div_pt}」处切换执行路径，{_format_leaves_hint(seq_leaves)}。",
            "high_risk": False,
            "checkpoint_ids": [seq_cp["id"]],
            "checkpoints": seq_cps,
            "leaves": seq_leaves,
        })

    for sm_idx, sm in enumerate(core_logic.get("state_machines") or []):
        if not isinstance(sm, dict):
            continue
        raw_sm_id = sm.get("id", "")
        sm_id = str(raw_sm_id) if _is_nonempty_str(raw_sm_id) else f"sm-{sm_idx}"
        sm_unit_id = f"unit:state_machine:{sm_id}"
        sm_cps: list[dict] = []
        for tr in sm.get("transitions") or []:
            if not isinstance(tr, dict) or tr.get("op") == "keep":
                continue
            op_zh = _OP_LABELS.get(str(tr.get("op") or ""), str(tr.get("op") or "变更"))
            fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
            ev = _clean_text(tr.get("event")) or "触发事件"
            disk_state = _clean_text(fp.get("disk")) or "无磁盘副作用"
            mem_state = _clean_text(fp.get("memory")) or "无内存残留"
            retry_policy = _clean_text(fp.get("retry")) or "支持重试恢复"
            sm_cps.append({
                "id": f"state_machine:{raw_sm_id}:{tr.get('id', '')}",
                "unit_id": sm_unit_id,
                "category": "state_machine",
                "title": (
                    f"{op_zh}状态转移 {raw_sm_id}.{tr.get('id', '')}："
                    f"由 {tr.get('from_state', '')} 迁移至 {tr.get('to_state', '')}"
                ),
                "detail": (
                    f"当触发「{ev}」失败或被拦截时："
                    f"磁盘态——{disk_state}；内存态——{mem_state}；重试恢复策略——{retry_policy}。"
                ),
                "leaves": list(tr.get("leaves") or []),
            })
        if sm_cps:
            sm_leaves = _collect_unit_leaves(sm_cps)
            units.append({
                "unit_id": sm_unit_id,
                "kind": "state_machine",
                "view_id": "view-logic",
                "target_id": f"sm-{sm_id}",
                "title": f"状态机异常转移图 {sm_id}：{sm.get('title', '')}".strip(),
                "impact_hint": (
                    f"含 {len(sm_cps)} 条非保留状态转移，属高风险异常三态恢复契约，"
                    f"需核对失败时磁盘态、内存态与重试策略，{_format_leaves_hint(sm_leaves)}。"
                ),
                "high_risk": True,
                "checkpoint_ids": [cp["id"] for cp in sm_cps],
                "checkpoints": sm_cps,
                "leaves": sm_leaves,
            })

    return units


def derive_review_checkpoints(plan: dict) -> list[dict]:
    """确定性导出面向人类决策的通顺人话审阅焦点清单，每项绑定所属图表决策单元 unit_id。"""
    return [cp for unit in derive_review_units(plan) for cp in unit["checkpoints"]]


def _canonical_ack_checkpoints(plan: dict) -> list[dict]:
    """生成用于 review_ack_digest 的确定性规范结构投影，覆盖全部非 keep 设计增量。"""
    norm = normalize_plan(plan)
    checkpoints: list[dict] = []

    for adr in norm.get("adrs") or []:
        if not isinstance(adr, dict):
            continue
        risk_tag = "高风险 " if adr.get("high_risk") else ""
        checkpoints.append({
            "id": f"adr:{adr.get('id', '')}",
            "category": "adr",
            "high_risk": bool(adr.get("high_risk")),
            "title": f"[{risk_tag}ADR] {adr.get('id', '')}: {adr.get('title', '')}",
            "detail": f"决策: {adr.get('decision', '')} | 权衡: {adr.get('tradeoff', '')}",
            "leaves": list(adr.get("leaves") or []),
        })

    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    for st in arch.get("state_ownership") or []:
        if not isinstance(st, dict) or st.get("op") == "keep":
            continue
        checkpoints.append({
            "id": f"state_ownership:{st.get('id', '')}",
            "category": "state_ownership",
            "title": f"[状态主权 {st.get('op', '')}/{st.get('kind', '')}] {st.get('id', '')} ({st.get('carrier', '')})",
            "detail": (
                f"owner={st.get('owner_module', '')} | derived_from={st.get('derived_from', '')} | "
                f"invalidated_by={st.get('invalidated_by', '')} | rebuilt_by={st.get('rebuilt_by', '')}"
            ),
            "leaves": list(st.get("leaves") or []),
        })

    for mod in arch.get("modules") or []:
        if not isinstance(mod, dict):
            continue
        for port in mod.get("ports") or []:
            if not isinstance(port, dict):
                continue
            if not port.get("breaking") and port.get("op") == "keep":
                continue
            kind_tag = "破坏性端口" if port.get("breaking") else "端口变更"
            checkpoints.append({
                "id": f"breaking_port:{mod.get('id', '')}.{port.get('name', '')}",
                "category": "breaking_port",
                "breaking": bool(port.get("breaking")),
                "title": f"[{kind_tag} {port.get('op', '')}] {mod.get('id', '')}.{port.get('name', '')}",
                "detail": f"signature={port.get('signature', '')} | symbols={','.join(port.get('symbols') or [])}",
                "leaves": list(port.get("leaves") or []),
            })

    for edge in arch.get("edges") or []:
        if not isinstance(edge, dict) or edge.get("op") == "keep":
            continue
        checkpoints.append({
            "id": f"arch_edge:{edge.get('from', '')}->{edge.get('to', '')}:{edge.get('contract', '')}",
            "category": "arch_edge",
            "title": f"[架构边变更 {edge.get('op', '')}] {edge.get('from', '')} -> {edge.get('to', '')} ({edge.get('contract', '')})",
            "detail": edge.get("reason", ""),
            "leaves": list(edge.get("leaves") or []),
        })

    core_logic = norm.get("core_logic") if isinstance(norm.get("core_logic"), dict) else {}
    for seq in core_logic.get("sequences") or []:
        if not isinstance(seq, dict):
            continue
        fork = seq.get("fork") if isinstance(seq.get("fork"), dict) else {}
        checkpoints.append({
            "id": f"sequence_fork:{seq.get('id', '')}",
            "category": "sequence_fork",
            "title": f"[时序分叉] {seq.get('id', '')}: {seq.get('title', '')}",
            "detail": (
                f"分叉点: {fork.get('divergence_point', '')} | "
                f"before: {fork.get('guard_before', '')} -> after: {fork.get('guard_after', '')}"
            ),
            "leaves": list(seq.get("leaves") or []),
        })

    for sm in core_logic.get("state_machines") or []:
        if not isinstance(sm, dict):
            continue
        for tr in sm.get("transitions") or []:
            if not isinstance(tr, dict) or tr.get("op") == "keep":
                continue
            fp = tr.get("failure_post") if isinstance(tr.get("failure_post"), dict) else {}
            checkpoints.append({
                "id": f"state_machine:{sm.get('id', '')}:{tr.get('id', '')}",
                "category": "state_machine",
                "title": f"[状态转移 {tr.get('op', '')}] {sm.get('id', '')}.{tr.get('id', '')}: {tr.get('from_state', '')} -> {tr.get('to_state', '')}",
                "detail": (
                    f"event={tr.get('event', '')} | "
                    f"failure_post(disk={fp.get('disk', '')}; memory={fp.get('memory', '')}; retry={fp.get('retry', '')})"
                ),
                "leaves": list(tr.get("leaves") or []),
            })

    return checkpoints


def review_ack_digest(plan: dict) -> str:
    """基于语义哈希与规范化审阅焦点投影计算确定性 64 位小写 hex 确认摘要。"""
    payload = {
        "semantic_sha256": semantic_hash(plan),
        "checkpoints": _canonical_ack_checkpoints(plan),
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def leaf_graph(plan: dict) -> dict[str, set[str]]:
    """展开域级与叶级 depends_on，返回 {full_leaf_id: set_of_prereq_full_leaf_ids}。"""
    domains = plan.get("domains") if isinstance(plan, dict) else None
    if not isinstance(domains, list):
        return {}

    domain_leaves: dict[str, list[str]] = {}
    for dom in domains:
        if not isinstance(dom, dict) or not _is_nonempty_str(dom.get("id")):
            continue
        dom_id = dom["id"]
        leaves = dom.get("leaves")
        if not isinstance(leaves, list):
            domain_leaves[dom_id] = []
            continue
        domain_leaves[dom_id] = [
            f"{dom_id}#{lf['id']}"
            for lf in leaves
            if isinstance(lf, dict) and _is_nonempty_str(lf.get("id"))
        ]

    graph: dict[str, set[str]] = {}
    for dom in domains:
        if not isinstance(dom, dict) or not _is_nonempty_str(dom.get("id")):
            continue
        dom_id = dom["id"]
        dom_prereqs: set[str] = set()
        d_deps = dom.get("depends_on")
        if isinstance(d_deps, list):
            for dep in d_deps:
                if not _is_nonempty_str(dep):
                    continue
                if "#" in dep:
                    dom_prereqs.add(dep)
                elif dep in domain_leaves:
                    dom_prereqs.update(domain_leaves[dep])

        leaves = dom.get("leaves")
        if not isinstance(leaves, list):
            continue
        for lf in leaves:
            if not isinstance(lf, dict) or not _is_nonempty_str(lf.get("id")):
                continue
            full_id = f"{dom_id}#{lf['id']}"
            prereqs = set(dom_prereqs)
            l_deps = lf.get("depends_on")
            if isinstance(l_deps, list):
                for dep in l_deps:
                    if not _is_nonempty_str(dep):
                        continue
                    prereqs.add(dep if "#" in dep else f"{dom_id}#{dep}")
            graph[full_id] = prereqs
    return graph


def _resolve_repo_root(repo_root, change_dir) -> Path | None:
    if repo_root is not None:
        return Path(repo_root)
    if change_dir is None:
        return None
    cur = Path(change_dir).resolve()
    for parent in (cur, *cur.parents):
        if parent.name == "openspec" and parent.parent != parent:
            return parent.parent
    return None


def _command_test_files(command: str, root: Path) -> list[Path]:
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in tokens:
        if not raw or raw.startswith("-"):
            continue
        base = raw.split("::", 1)[0]
        if base.endswith(".py"):
            cand = root / base
            if cand.is_file() and cand not in seen:
                seen.add(cand)
                found.append(cand)
        elif "." in base and "/" not in base and "=" not in base:
            parts = base.split(".")
            for idx in range(len(parts), 0, -1):
                cand = root / ("/".join(parts[:idx]) + ".py")
                if cand.is_file():
                    if cand not in seen:
                        seen.add(cand)
                        found.append(cand)
                    break
    return found


def _file_uses_mock(path: Path) -> bool:
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        return _MOCK_REGEX.search(source) is not None

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in ("mock", "unittest.mock") or alias.name.startswith(("mock.", "unittest.mock.")):
                    return True
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod in ("mock", "unittest.mock") or mod.startswith(("mock.", "unittest.mock.")):
                return True
            if mod == "unittest" and any(a.name == "mock" for a in node.names):
                return True
            if any(a.name in _MOCK_IDENT_NAMES for a in node.names):
                return True
        elif isinstance(node, ast.Name) and node.id in _MOCK_IDENT_NAMES:
            return True
        elif isinstance(node, ast.Attribute) and node.attr in _MOCK_ATTR_NAMES:
            return True
        elif isinstance(node, ast.arg) and node.arg == "monkeypatch":
            return True
    return False


def _is_test_consumer_path(path_part: str) -> bool:
    norm = path_part.strip().replace("\\", "/")
    if norm.startswith("./"):
        norm = norm[2:]
    if norm.startswith("tests/") or "/tests/" in norm:
        return True
    fname = PurePosixPath(norm).name
    if fname.startswith("test_") and fname.endswith(".py"):
        return True
    return fname.endswith(_TEST_FILE_EXTS)


def _find_cycle(graph: dict[str, set[str]]) -> list[str] | None:
    color = {node: 0 for node in graph}
    stack: list[str] = []

    def dfs(node: str) -> list[str] | None:
        color[node] = 1
        stack.append(node)
        for dep in sorted(graph[node]):
            if dep not in graph:
                continue
            if color[dep] == 1:
                return stack[stack.index(dep):] + [dep]
            if color[dep] == 0:
                cy = dfs(dep)
                if cy is not None:
                    return cy
        stack.pop()
        color[node] = 2
        return None

    for node in sorted(graph):
        if color[node] == 0:
            cy = dfs(node)
            if cy is not None:
                return cy
    return None


def _check_deprecated_v1(plan: dict, lines: list[str]) -> int:
    deprecated = []
    if "dataflow" in plan:
        deprecated.append("dataflow")
    arch = plan.get("architecture")
    if isinstance(arch, dict) and "allow_edges" in arch:
        deprecated.append("architecture.allow_edges")
    if deprecated:
        return fail(lines, f"plan:检测到已废弃的 v1 字段: {', '.join(deprecated)} (✗R43)", "plan:废弃字段残留")
    return 0


def _check_top_level(plan, lines: list[str]) -> int:
    if not isinstance(plan, dict):
        missing = ["root(非字典)"]
    else:
        missing = []
        for key in _TOP_STR_KEYS:
            if not _is_nonempty_str(plan.get(key)):
                missing.append(key)
        for key in _TOP_DICT_KEYS:
            val = plan.get(key)
            if not isinstance(val, dict) or not val:
                missing.append(key)
        if not isinstance(plan.get("core_logic"), dict):
            missing.append("core_logic")
        for key in _TOP_LIST_KEYS:
            val = plan.get(key)
            if not isinstance(val, list) or len(val) == 0:
                missing.append(key)
    if missing:
        return fail(lines, f"plan:顶层必填段缺失或为空: {', '.join(missing)}", "plan:顶层缺段")
    return 0


def _check_adrs_and_architecture(adrs, arch, lines: list[str]) -> int:
    errs: list[str] = []

    if isinstance(adrs, list):
        seen_adr_ids: set[str] = set()
        for idx, adr in enumerate(adrs):
            if not isinstance(adr, dict):
                errs.append(f"adrs[{idx}] 非字典")
                continue
            aid = adr.get("id")
            if not _is_nonempty_str(aid):
                errs.append(f"adrs[{idx}].id 为空")
            elif aid in seen_adr_ids:
                errs.append(f"ADR id 重复: {aid}")
            else:
                seen_adr_ids.add(aid)
            label = aid or f"adrs[{idx}]"
            for req in ("title", "decision", "tradeoff"):
                if not _is_nonempty_str(adr.get(req)):
                    errs.append(f"{label}.{req} 为空")
            if not isinstance(adr.get("high_risk"), bool):
                errs.append(f"{label}.high_risk 非 bool")
            rejs = adr.get("rejected_alternatives")
            if not isinstance(rejs, list) or len(rejs) == 0:
                errs.append(f"{label}.rejected_alternatives 为空")
            else:
                for r_idx, alt in enumerate(rejs):
                    if (
                        not isinstance(alt, dict)
                        or not _is_nonempty_str(alt.get("option"))
                        or not _is_nonempty_str(alt.get("reason"))
                    ):
                        errs.append(f"{label}.rejected_alternatives[{r_idx}] 缺 option/reason")

    if isinstance(arch, dict) and arch:
        if not isinstance(arch.get("strict_edges"), bool):
            errs.append("architecture.strict_edges 非 bool")

        modules = arch.get("modules")
        module_ids: set[str] = set()
        if not isinstance(modules, list) or len(modules) == 0:
            errs.append("architecture.modules 为空")
        else:
            for idx, mod in enumerate(modules):
                if not isinstance(mod, dict):
                    errs.append(f"modules[{idx}] 非字典")
                    continue
                mid = mod.get("id")
                if not _is_nonempty_str(mid):
                    errs.append(f"modules[{idx}].id 为空")
                elif mid in module_ids:
                    errs.append(f"模块 id 重复: {mid}")
                else:
                    module_ids.add(mid)
                mlabel = mid or f"modules[{idx}]"
                for req in ("path_prefix", "role"):
                    if not _is_nonempty_str(mod.get(req)):
                        errs.append(f"{mlabel}.{req} 为空")
                mop = mod.get("op")
                if mop not in _VALID_OPS:
                    errs.append(f"{mlabel}.op 非法({mop})")
                ports = mod.get("ports")
                if not isinstance(ports, list) or (mop != "remove" and len(ports) == 0):
                    errs.append(f"{mlabel}.ports 缺失或为空")
                elif isinstance(ports, list):
                    for p_idx, port in enumerate(ports):
                        if not isinstance(port, dict):
                            errs.append(f"{mlabel}.ports[{p_idx}] 非字典")
                            continue
                        pname = port.get("name")
                        plabel = f"{mlabel}.{pname or f'ports[{p_idx}]'}"
                        if not _is_nonempty_str(pname) or not _is_nonempty_str(port.get("signature")):
                            errs.append(f"{plabel} 缺 name/signature")
                        if not _is_nonempty_str_list(port.get("symbols")):
                            errs.append(f"{plabel}.symbols 非空字符串列表校验失败")
                        if port.get("op") not in _VALID_OPS:
                            errs.append(f"{plabel}.op 非法({port.get('op')})")
                        if not isinstance(port.get("breaking"), bool):
                            errs.append(f"{plabel}.breaking 非 bool")

        active_edge_pairs: set[tuple[str, str]] = set()
        edges = arch.get("edges")
        if not isinstance(edges, list):
            errs.append("architecture.edges 非列表")
        else:
            for idx, edge in enumerate(edges):
                if not isinstance(edge, dict):
                    errs.append(f"edges[{idx}] 非字典")
                    continue
                src, dst = edge.get("from"), edge.get("to")
                eop = edge.get("op")
                if not _is_nonempty_str(src) or not _is_nonempty_str(dst):
                    errs.append(f"edges[{idx}] 缺 from/to")
                elif module_ids and (src not in module_ids or dst not in module_ids):
                    errs.append(f"edges[{idx}] 引用未声明模块 {src}->{dst}")
                elif src == dst:
                    errs.append(f"edges[{idx}] 存在自环 {src}->{dst}")
                if not _is_nonempty_str(edge.get("contract")) or not _is_nonempty_str(edge.get("reason")):
                    errs.append(f"edges[{idx}] 缺 contract/reason")
                if eop not in _VALID_OPS:
                    errs.append(f"edges[{idx}].op 非法({eop})")
                elif _is_nonempty_str(src) and _is_nonempty_str(dst) and eop != "remove":
                    active_edge_pairs.add((src, dst))

        f_edges = arch.get("forbidden_edges")
        if not isinstance(f_edges, list):
            errs.append("architecture.forbidden_edges 非列表")
        else:
            for idx, fe in enumerate(f_edges):
                if not isinstance(fe, dict):
                    errs.append(f"forbidden_edges[{idx}] 非字典")
                    continue
                src, dst = fe.get("from"), fe.get("to")
                if not _is_nonempty_str(src) or not _is_nonempty_str(dst):
                    errs.append(f"forbidden_edges[{idx}] 缺 from/to")
                elif module_ids and (src not in module_ids or dst not in module_ids):
                    errs.append(f"forbidden_edges[{idx}] 引用未声明模块 {src}->{dst}")
                if not _is_nonempty_str(fe.get("reason")):
                    errs.append(f"forbidden_edges[{idx}].reason 为空")
                if (src, dst) in active_edge_pairs:
                    errs.append(f"forbidden_edges[{idx}] 与活跃边冲突 {src}->{dst}")

        ownership = arch.get("state_ownership")
        if not isinstance(ownership, list) or len(ownership) == 0:
            errs.append("architecture.state_ownership 为空")
        else:
            seen_state_ids: set[str] = set()
            for idx, st in enumerate(ownership):
                if not isinstance(st, dict):
                    errs.append(f"state_ownership[{idx}] 非字典")
                    continue
                sid = st.get("id")
                if not _is_nonempty_str(sid):
                    errs.append(f"state_ownership[{idx}].id 为空")
                elif sid in seen_state_ids:
                    errs.append(f"state_ownership id 重复: {sid}")
                else:
                    seen_state_ids.add(sid)
                slabel = sid or f"state_ownership[{idx}]"
                kind = st.get("kind")
                if kind not in _VALID_OWNERSHIP_KINDS:
                    errs.append(f"{slabel}.kind 非法({kind})")
                if not _is_nonempty_str(st.get("carrier")):
                    errs.append(f"{slabel}.carrier 为空")
                owner = st.get("owner_module")
                if not _is_nonempty_str(owner) or (module_ids and owner not in module_ids):
                    errs.append(f"{slabel}.owner_module 非已声明模块({owner})")
                if st.get("op") not in _VALID_OPS:
                    errs.append(f"{slabel}.op 非法({st.get('op')})")
                for field in ("derived_from", "invalidated_by", "rebuilt_by"):
                    val = st.get(field)
                    if not _is_nonempty_str(val):
                        errs.append(f"{slabel}.{field} 为空")
                    elif kind == "projection" and val.strip() == "-":
                        errs.append(f"{slabel} projection.{field} 为 '-'")

    if errs:
        return fail(lines, f"plan:架构增量非法: {'; '.join(errs)} (✗R43)", "plan:架构增量非法")
    return 0


def _check_flow_steps(steps, label: str, require_nonempty: bool, errs: list[str]) -> None:
    if not isinstance(steps, list):
        errs.append(f"{label} 非列表")
        return
    if require_nonempty and len(steps) == 0:
        errs.append(f"{label} 为空")
        return
    for idx, step in enumerate(steps):
        if (
            not isinstance(step, dict)
            or not _is_nonempty_str(step.get("from"))
            or not _is_nonempty_str(step.get("to"))
            or not _is_nonempty_str(step.get("action"))
        ):
            errs.append(f"{label}[{idx}] 缺 from/to/action")


def _check_core_logic(core_logic, lines: list[str]) -> int:
    if not isinstance(core_logic, dict):
        return fail(lines, "plan:核心逻辑建模缺失: core_logic 非字典 (✗R43)", "plan:核心逻辑建模缺失")

    errs: list[str] = []
    seqs = core_logic.get("sequences")
    sms = core_logic.get("state_machines")
    if not isinstance(seqs, list):
        errs.append("core_logic.sequences 非列表")
        seqs = []
    if not isinstance(sms, list):
        errs.append("core_logic.state_machines 非列表")
        sms = []
    if not errs and len(seqs) == 0 and len(sms) == 0:
        errs.append("sequences 与 state_machines 均为空")

    seen_seq_ids: set[str] = set()
    for idx, seq in enumerate(seqs):
        if not isinstance(seq, dict):
            errs.append(f"sequences[{idx}] 非字典")
            continue
        qid = seq.get("id")
        if not _is_nonempty_str(qid):
            errs.append(f"sequences[{idx}].id 为空")
        elif qid in seen_seq_ids:
            errs.append(f"sequence id 重复: {qid}")
        else:
            seen_seq_ids.add(qid)
        qlabel = qid or f"sequences[{idx}]"
        if not _is_nonempty_str(seq.get("title")):
            errs.append(f"{qlabel}.title 为空")
        if not _is_nonempty_str_list(seq.get("participants")):
            errs.append(f"{qlabel}.participants 为空")
        _check_flow_steps(seq.get("shared_prefix"), f"{qlabel}.shared_prefix", False, errs)
        _check_flow_steps(seq.get("shared_suffix"), f"{qlabel}.shared_suffix", False, errs)
        fork = seq.get("fork")
        if not isinstance(fork, dict):
            errs.append(f"{qlabel}.fork 缺失")
        else:
            for key in ("divergence_point", "guard_before", "guard_after", "equivalence"):
                if not _is_nonempty_str(fork.get(key)):
                    errs.append(f"{qlabel}.fork.{key} 为空")
            _check_flow_steps(fork.get("branch_before"), f"{qlabel}.fork.branch_before", True, errs)
            _check_flow_steps(fork.get("branch_after"), f"{qlabel}.fork.branch_after", True, errs)

    seen_sm_ids: set[str] = set()
    for idx, sm in enumerate(sms):
        if not isinstance(sm, dict):
            errs.append(f"state_machines[{idx}] 非字典")
            continue
        smid = sm.get("id")
        if not _is_nonempty_str(smid):
            errs.append(f"state_machines[{idx}].id 为空")
        elif smid in seen_sm_ids:
            errs.append(f"state_machine id 重复: {smid}")
        else:
            seen_sm_ids.add(smid)
        slabel = smid or f"state_machines[{idx}]"
        if not _is_nonempty_str(sm.get("title")):
            errs.append(f"{slabel}.title 为空")
        states = sm.get("states")
        if not _is_nonempty_str_list(states):
            errs.append(f"{slabel}.states 为空")
            state_set: set[str] = set()
        else:
            state_set = {s.strip() for s in states}
        if not _is_nonempty_str_list(sm.get("invariants")):
            errs.append(f"{slabel}.invariants 为空")
        trs = sm.get("transitions")
        if not isinstance(trs, list) or len(trs) == 0:
            errs.append(f"{slabel}.transitions 为空")
        else:
            seen_tr_ids: set[str] = set()
            for t_idx, tr in enumerate(trs):
                if not isinstance(tr, dict):
                    errs.append(f"{slabel}.transitions[{t_idx}] 非字典")
                    continue
                tid = tr.get("id")
                if not _is_nonempty_str(tid):
                    errs.append(f"{slabel}.transitions[{t_idx}].id 为空")
                elif tid in seen_tr_ids:
                    errs.append(f"{slabel} transition id 重复: {tid}")
                else:
                    seen_tr_ids.add(tid)
                tlabel = f"{slabel}.{tid or f'transitions[{t_idx}]'}"
                for sfield in ("from_state", "to_state"):
                    sval = tr.get(sfield)
                    if not _is_nonempty_str(sval) or (state_set and sval.strip() not in state_set):
                        errs.append(f"{tlabel}.{sfield} 非已声明状态({sval})")
                for tfield in ("event", "guard", "action"):
                    if not _is_nonempty_str(tr.get(tfield)):
                        errs.append(f"{tlabel}.{tfield} 为空")
                if tr.get("op") not in _VALID_OPS:
                    errs.append(f"{tlabel}.op 非法({tr.get('op')})")
                fp = tr.get("failure_post")
                if not isinstance(fp, dict):
                    errs.append(f"{tlabel}.failure_post 缺失")
                else:
                    for fp_key in ("disk", "memory", "retry"):
                        fp_val = fp.get(fp_key)
                        if not _is_nonempty_str(fp_val) or fp_val.strip() == "-":
                            errs.append(f"{tlabel}.failure_post.{fp_key} 无效")

    if errs:
        return fail(lines, f"plan:核心逻辑建模缺失: {'; '.join(errs)} (✗R43)", "plan:核心逻辑建模缺失")
    return 0


def _check_delta_leaf_mapping(plan: dict, all_leaf_ids: set[str], lines: list[str]) -> int:
    missing: list[str] = []

    def check_leaves(label: str, item, require_nonempty: bool) -> None:
        if not isinstance(item, dict):
            return
        leaves = item.get("leaves")
        if not isinstance(leaves, list):
            missing.append(f"{label} 缺 leaves 列表")
            return
        if require_nonempty and len(leaves) == 0:
            missing.append(f"{label} 非 keep 增量缺少承载叶")
            return
        for lid in leaves:
            if not _is_nonempty_str(lid) or (all_leaf_ids and lid not in all_leaf_ids):
                missing.append(f"{label} 引用未知叶 {lid}")

    for idx, adr in enumerate(plan.get("adrs") or []):
        aid = adr.get("id") if isinstance(adr, dict) else None
        check_leaves(f"adrs[{aid or idx}]", adr, True)

    arch = plan.get("architecture")
    if isinstance(arch, dict):
        for idx, mod in enumerate(arch.get("modules") or []):
            if not isinstance(mod, dict):
                continue
            mid = mod.get("id") or str(idx)
            check_leaves(f"module:{mid}", mod, mod.get("op") != "keep")
            for p_idx, port in enumerate(mod.get("ports") or []):
                if not isinstance(port, dict):
                    continue
                pname = port.get("name") or str(p_idx)
                check_leaves(f"port:{mid}.{pname}", port, port.get("op") != "keep")
        for idx, edge in enumerate(arch.get("edges") or []):
            if not isinstance(edge, dict):
                continue
            elabel = f"edge:{edge.get('from', '?')}->{edge.get('to', '?')}[{idx}]"
            check_leaves(elabel, edge, edge.get("op") != "keep")
        for idx, st in enumerate(arch.get("state_ownership") or []):
            if not isinstance(st, dict):
                continue
            slabel = f"state:{st.get('id') or idx}"
            check_leaves(slabel, st, st.get("op") != "keep")

    cl = plan.get("core_logic")
    if isinstance(cl, dict):
        for idx, seq in enumerate(cl.get("sequences") or []):
            if not isinstance(seq, dict):
                continue
            check_leaves(f"sequence:{seq.get('id') or idx}", seq, True)
        for idx, sm in enumerate(cl.get("state_machines") or []):
            if not isinstance(sm, dict):
                continue
            smid = sm.get("id") or str(idx)
            for t_idx, tr in enumerate(sm.get("transitions") or []):
                if not isinstance(tr, dict):
                    continue
                tid = tr.get("id") or str(t_idx)
                check_leaves(f"transition:{smid}.{tid}", tr, tr.get("op") != "keep")

    if missing:
        return fail(lines, f"plan:增量缺叶映射: {'; '.join(missing)} (✗R43)", "plan:增量缺叶映射")
    return 0


def _check_symptom(symptom: dict, root: Path | None, lines: list[str]) -> tuple[int, set[str]]:
    bad = 0
    declared_symptoms: set[str] = set()
    sym_errs: list[str] = []

    quotes = symptom.get("user_quotes")
    if not isinstance(quotes, list) or len(quotes) == 0:
        sym_errs.append("user_quotes 为空")
    else:
        for idx, item in enumerate(quotes):
            if not isinstance(item, dict) or not _is_nonempty_str(item.get("id")) or not _is_nonempty_str(item.get("quote")):
                sym_errs.append(f"user_quotes[{idx}] 缺 id/quote")
            else:
                declared_symptoms.add(item["id"].strip())

    anchor_test = symptom.get("anchor_test")
    cmd = ""
    if not isinstance(anchor_test, dict):
        sym_errs.append("anchor_test 缺失")
    else:
        if not _is_nonempty_str(anchor_test.get("command")):
            sym_errs.append("anchor_test.command 为空")
        else:
            cmd = anchor_test["command"]
        if not _is_nonempty_str_list(anchor_test.get("test_cases")):
            sym_errs.append("anchor_test.test_cases 为空")
        if not _is_nonempty_str(anchor_test.get("red_log")):
            sym_errs.append("anchor_test.red_log 为空")

    must_no = symptom.get("must_answer_no")
    if not isinstance(must_no, dict) or not isinstance(must_no.get("answer"), str) or not must_no["answer"].strip().startswith("不会"):
        sym_errs.append("must_answer_no.answer 未以「不会」开头")

    if sym_errs:
        bad += fail(lines, f"plan:症状或必答一问未满足: {'; '.join(sym_errs)}", "plan:必答一问未否定")

    if cmd and root is not None:
        mocked = []
        for tfile in _command_test_files(cmd, root):
            if _file_uses_mock(tfile):
                try:
                    rel = tfile.relative_to(root).as_posix()
                except ValueError:
                    rel = str(tfile)
                mocked.append(rel)
        if mocked:
            bad += fail(lines, f"plan:症状锚测试含 mock {mocked[0]}:1 (✗R14)", "plan:症状锚含mock")

    return bad, declared_symptoms


def _check_domains_and_leaves(domains: list, declared_symptoms: set[str], lines: list[str]) -> tuple[int, set[str], set[str]]:
    bad = 0
    all_domain_ids: set[str] = set()
    all_leaf_ids: set[str] = set()
    missing_fields: list[str] = []
    orphan_leaves: list[str] = []
    anchor_mismatches: list[str] = []
    bad_consumer_fmt: list[str] = []
    test_consumers: list[tuple[str, str]] = []

    for d_idx, dom in enumerate(domains):
        if not isinstance(dom, dict) or not _is_nonempty_str(dom.get("id")):
            missing_fields.append(f"domains[{d_idx}].id")
            continue
        dom_id = dom["id"]
        if dom_id in all_domain_ids:
            missing_fields.append(f"重复域 {dom_id}")
        all_domain_ids.add(dom_id)
        leaves = dom.get("leaves")
        if not isinstance(leaves, list) or len(leaves) == 0:
            missing_fields.append(f"{dom_id}.leaves")
            continue

        for l_idx, leaf in enumerate(leaves):
            if not isinstance(leaf, dict):
                missing_fields.append(f"{dom_id}.leaves[{l_idx}]")
                continue
            lid = leaf.get("id")
            full_id = f"{dom_id}#{lid}" if _is_nonempty_str(lid) else f"{dom_id}#[{l_idx}]"
            if _is_nonempty_str(lid):
                if full_id in all_leaf_ids:
                    missing_fields.append(f"重复叶 {full_id}")
                all_leaf_ids.add(full_id)

            anchors = leaf.get("anchors")
            verify = leaf.get("verify")
            if (
                not _is_nonempty_str(lid)
                or not _is_nonempty_str(leaf.get("goal"))
                or not _is_nonempty_str_list(leaf.get("touches"))
                or not _is_nonempty_str(verify)
                or not isinstance(anchors, dict)
            ):
                missing_fields.append(full_id)

            sids = leaf.get("symptom_ids")
            if not _is_nonempty_str_list(sids) or (declared_symptoms and any(s.strip() not in declared_symptoms for s in sids)):
                orphan_leaves.append(full_id)

            if isinstance(anchors, dict):
                pos = anchors.get("pos")
                neg = anchors.get("neg")
                if not _is_nonempty_str_list(pos) or not _is_nonempty_str_list(neg):
                    anchor_mismatches.append(full_id)
                elif _is_nonempty_str(verify) and any(a not in verify for a in (*pos, *neg)):
                    anchor_mismatches.append(full_id)

                consumer = anchors.get("consumer")
                if not isinstance(consumer, str) or "#" not in consumer:
                    bad_consumer_fmt.append(full_id)
                else:
                    cpath, csym = consumer.split("#", 1)
                    if not cpath.strip() or not csym.strip():
                        bad_consumer_fmt.append(full_id)
                    elif _is_test_consumer_path(cpath):
                        test_consumers.append((full_id, consumer))

    if missing_fields:
        bad += fail(lines, f"plan:叶字段缺失 {', '.join(missing_fields)}", "plan:叶字段缺失")
    if orphan_leaves:
        bad += fail(lines, f"plan:叶 {orphan_leaves[0]} 无有效症状溯源 (✗R34)", "plan:叶缺症状溯源")
    if anchor_mismatches:
        bad += fail(lines, f"plan:叶 {anchor_mismatches[0]} 正负锚与验证命令不一致 (✗R29)", "plan:三锚不一致")
    if bad_consumer_fmt:
        bad += fail(lines, f"plan:叶 {bad_consumer_fmt[0]} 消费者锚需满足 <路径>#<记号>", "plan:消费者锚格式")
    if test_consumers:
        fid, cval = test_consumers[0]
        bad += fail(lines, f"plan:叶 {fid} 消费者锚指向测试文件 {cval} (✗R14)", "plan:消费者锚指向测试")

    return bad, all_domain_ids, all_leaf_ids


def _check_contracts(contracts: list, all_leaf_ids: set[str], lines: list[str]) -> int:
    seen_ids: set[str] = set()
    errs: list[str] = []
    for idx, c in enumerate(contracts):
        if not isinstance(c, dict):
            errs.append(f"contracts[{idx}] 非字典")
            continue
        cid = c.get("id")
        if not _is_nonempty_str(cid):
            errs.append(f"contracts[{idx}].id 为空")
        elif cid in seen_ids:
            errs.append(f"契约 id 重复: {cid}")
        else:
            seen_ids.add(cid)

        kind = c.get("kind")
        if kind not in ("MUST", "MUST-NOT"):
            errs.append(f"{cid or idx}: kind 非法({kind})")

        witness = c["witness"] if "witness" in c else "test"
        if witness not in ("test", "detector", "unjudged"):
            errs.append(f"{cid or idx}: witness 非法({witness})")

        leaf_ref = c["leaf"] if "leaf" in c else "-"
        if not _is_nonempty_str(leaf_ref):
            errs.append(f"{cid or idx}: leaf 为空")
        elif leaf_ref != "-" and all_leaf_ids and leaf_ref not in all_leaf_ids:
            errs.append(f"{cid or idx}: leaf 不存在({leaf_ref})")

    if errs:
        return fail(lines, f"plan:契约字段非法: {'; '.join(errs)}", "plan:契约字段非法")
    return 0


def _check_dependencies(plan: dict, domains: list, all_domain_ids: set[str], all_leaf_ids: set[str], lines: list[str]) -> int:
    bad = 0
    missing_deps: list[str] = []
    for dom in domains:
        if not isinstance(dom, dict) or not _is_nonempty_str(dom.get("id")):
            continue
        dom_id = dom["id"]
        d_deps = dom.get("depends_on", [])
        if not isinstance(d_deps, list):
            missing_deps.append(f"{dom_id}.depends_on 非列表")
        else:
            for dep in d_deps:
                if not _is_nonempty_str(dep):
                    missing_deps.append(f"{dom_id} 存在空依赖")
                elif "#" in dep and dep not in all_leaf_ids:
                    missing_deps.append(f"{dom_id} -> {dep}")
                elif "#" not in dep and dep not in all_domain_ids:
                    missing_deps.append(f"{dom_id} -> {dep}")

        leaves = dom.get("leaves")
        if not isinstance(leaves, list):
            continue
        for lf in leaves:
            if not isinstance(lf, dict) or not _is_nonempty_str(lf.get("id")):
                continue
            full_id = f"{dom_id}#{lf['id']}"
            l_deps = lf.get("depends_on", [])
            if not isinstance(l_deps, list):
                missing_deps.append(f"{full_id}.depends_on 非列表")
            else:
                for dep in l_deps:
                    if not _is_nonempty_str(dep):
                        missing_deps.append(f"{full_id} 存在空依赖")
                        continue
                    target = dep if "#" in dep else f"{dom_id}#{dep}"
                    if target not in all_leaf_ids:
                        missing_deps.append(f"{full_id} -> {dep}")

    if missing_deps:
        bad += fail(lines, f"plan:依赖目标缺失: {', '.join(missing_deps)}", "plan:依赖目标缺失")

    cycle = _find_cycle(leaf_graph(plan))
    if cycle is not None:
        cycle_str = " -> ".join(cycle)
        bad += fail(lines, f"plan:依赖图成环 {cycle_str} (✗R02)", "plan:依赖成环")
    return bad


def validate_plan(plan: dict, repo_root=None, change_dir=None) -> tuple[int, list[str]]:
    """对计划结构执行规划期静态校验，返回 (rc, verdict_lines)。"""
    lines: list[str] = []
    if isinstance(plan, dict) and _check_deprecated_v1(plan, lines):
        return 1, lines

    bad = _check_top_level(plan, lines)
    if not isinstance(plan, dict):
        return (1, lines) if bad else (0, lines)

    root = _resolve_repo_root(repo_root, change_dir)

    declared_symptoms: set[str] = set()
    symptom = plan.get("symptom")
    if isinstance(symptom, dict) and symptom:
        s_bad, declared_symptoms = _check_symptom(symptom, root, lines)
        bad += s_bad

    all_domain_ids: set[str] = set()
    all_leaf_ids: set[str] = set()
    domains = plan.get("domains")
    if isinstance(domains, list) and len(domains) > 0:
        d_bad, all_domain_ids, all_leaf_ids = _check_domains_and_leaves(domains, declared_symptoms, lines)
        bad += d_bad

    contracts = plan.get("contracts")
    if isinstance(contracts, list) and len(contracts) > 0:
        bad += _check_contracts(contracts, all_leaf_ids, lines)

    if isinstance(domains, list) and len(domains) > 0:
        bad += _check_dependencies(plan, domains, all_domain_ids, all_leaf_ids, lines)

    bad += _check_adrs_and_architecture(plan.get("adrs"), plan.get("architecture"), lines)
    bad += _check_core_logic(plan.get("core_logic"), lines)
    if isinstance(domains, list) and len(domains) > 0:
        bad += _check_delta_leaf_mapping(plan, all_leaf_ids, lines)

    if bad:
        return 1, lines
    ok(lines, f"plan:{plan.get('change', '-')} 规划校验通过", "plan:校验通过")
    return 0, lines


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="plan_ir.py", description="结构化计划解析与校验")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "hash"):
        p = sub.add_parser(name)
        p.add_argument("target", help="变更目录或 plan.json/plan.yaml 路径")
        p.add_argument("--repo", default=None, help="仓库根目录")

    args = parser.parse_args(argv)
    target_path = Path(args.target)
    try:
        plan = load_plan(target_path)
    except (FileNotFoundError, ValueError, ImportError, json.JSONDecodeError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 2

    if args.cmd == "hash":
        print(semantic_hash(plan))
        return 0

    change_dir = str(target_path if target_path.is_dir() else target_path.parent)
    rc, lines = validate_plan(plan, repo_root=args.repo, change_dir=change_dir)
    print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
