#!/usr/bin/env python3
"""结构化计划真源解析与规划期静态校验（⚙ plan_ir）。

支持 plan.json 零外部硬依赖解析与 plan.yaml 透明归一化，机判顶层结构、
症状三件与禁被测 mock 锚、叶级症状溯源、三锚一致与非测试消费者锚、
契约表合法性及展开后叶级依赖图无环 DAG，并提供确定性语义哈希。
"""
from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import math
import os
import re
import shlex
import subprocess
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
_TEST_TOUCH_EXTS = (
    "_test.py",
    "_test.go",
    "_test.rs",
    ".spec.ts",
    ".test.ts",
    ".spec.js",
    ".test.js",
)


def is_v3_plan(plan: dict) -> bool:
    """判断计划是否为 Plan IR v3 结构。"""
    if not isinstance(plan, dict):
        return False
    if plan.get("schema_version") in (3, "3", "v3"):
        return True
    if "expected_breaks" in plan:
        return True
    symptom = plan.get("symptom")
    return isinstance(symptom, dict) and "witness_script" in symptom


def leaf_weight(leaf: dict) -> float:
    """返回叶任务正权重，缺失或非法时回退 1.0。"""
    if not isinstance(leaf, dict):
        return 1.0
    raw = leaf.get("weight", 1.0)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return 1.0
    val = float(raw)
    if not math.isfinite(val) or val <= 0:
        return 1.0
    return val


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

    if is_v3_plan(plan):
        plan["schema_version"] = 3
        if plan.get("expected_breaks") is None:
            plan["expected_breaks"] = []
        plan["allow_test_touches"] = bool(plan.get("allow_test_touches", False))

        symptom = plan.get("symptom")
        if isinstance(symptom, dict) and symptom.get("witness_script") is None:
            symptom["witness_script"] = "harness/symptom_witness"

        if isinstance(domains, list):
            for dom in domains:
                if not isinstance(dom, dict):
                    continue
                leaves = dom.get("leaves")
                if not isinstance(leaves, list):
                    continue
                for leaf in leaves:
                    if not isinstance(leaf, dict):
                        continue
                    leaf.setdefault("depends_on", [])
                    if leaf.get("atomic_reason") is None:
                        leaf["atomic_reason"] = ""
                    raw_w = leaf.get("weight")
                    est = leaf.get("estimated_lines")
                    if "weight" in leaf and isinstance(raw_w, (int, float)) and not isinstance(raw_w, bool):
                        leaf["weight"] = float(raw_w)
                    elif isinstance(est, (int, float)) and not isinstance(est, bool) and est > 0:
                        leaf["weight"] = round(max(0.2, float(est) / 25.0), 3)
                    else:
                        leaf["weight"] = 1.0
                    if leaf.get("verify") is None:
                        leaf["verify"] = "harness/wo_verify"
                    if leaf.get("anchors") is None:
                        leaf["anchors"] = {"pos": [], "neg": [], "consumer": ""}
                    elif isinstance(leaf["anchors"], dict):
                        leaf["anchors"].setdefault("pos", [])
                        leaf["anchors"].setdefault("neg", [])
                        if leaf["anchors"].get("consumer") is None:
                            leaf["anchors"]["consumer"] = ""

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
    v3 = is_v3_plan(norm)
    domains = []
    for dom in norm.get("domains") or []:
        if not isinstance(dom, dict):
            continue
        leaves = []
        for leaf in dom.get("leaves") or []:
            if not isinstance(leaf, dict):
                continue
            leaf_entry = {
                "id": leaf.get("id"),
                "goal": leaf.get("goal"),
                "symptom_ids": leaf.get("symptom_ids"),
                "depends_on": leaf.get("depends_on", []),
                "touches": leaf.get("touches"),
                "verify": leaf.get("verify"),
                "anchors": leaf.get("anchors"),
            }
            if v3:
                leaf_entry["atomic_reason"] = leaf.get("atomic_reason", "")
                leaf_entry["weight"] = leaf.get("weight")
            leaves.append(leaf_entry)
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
    if v3:
        locked["schema_version"] = norm.get("schema_version", 3)
        locked["expected_breaks"] = norm.get("expected_breaks", [])
        locked["allow_test_touches"] = bool(norm.get("allow_test_touches", False))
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


def _extract_expected_break(idx: int, item) -> tuple[str, str, str, list[str]]:
    """从 expected_breaks 条目提取 (break_id, target, reason, leaves)。"""
    if isinstance(item, dict):
        bid = (
            _clean_text(item.get("id"))
            or _clean_text(item.get("target"))
            or _clean_text(item.get("symbol"))
            or _clean_text(item.get("test"))
            or _clean_text(item.get("name"))
            or f"eb-{idx + 1}"
        )
        target = (
            _clean_text(item.get("target"))
            or _clean_text(item.get("symbol"))
            or _clean_text(item.get("test"))
            or _clean_text(item.get("path"))
            or bid
        )
        reason = (
            _clean_text(item.get("reason"))
            or _clean_text(item.get("impact"))
            or _clean_text(item.get("description"))
            or "经审阅允许的预期破坏"
        )
        leaves = list(item.get("leaves") or []) if isinstance(item.get("leaves"), list) else []
        return bid, target, reason, leaves
    text = _clean_text(str(item)) if item is not None else ""
    bid = f"eb-{idx + 1}"
    return bid, text or bid, text or "经审阅允许的预期破坏", []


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

    n_expected_break = 0
    if is_v3_plan(norm):
        expected_breaks = norm.get("expected_breaks")
        if isinstance(expected_breaks, list) and len(expected_breaks) > 0:
            seen_eb_ids: set[str] = set()
            for eb_idx, eb in enumerate(expected_breaks):
                bid, target, reason, eb_leaves = _extract_expected_break(eb_idx, eb)
                if bid in seen_eb_ids:
                    bid = f"{bid}-{eb_idx + 1}"
                seen_eb_ids.add(bid)
                n_expected_break += 1
                arch_cps.append({
                    "id": f"expected_break:{bid}",
                    "unit_id": arch_unit_id,
                    "category": "expected_break",
                    "breaking": True,
                    "title": f"预期破坏确认 {target}",
                    "detail": f"经审阅允许的预期破坏说明：{reason}。",
                    "leaves": eb_leaves,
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
        if n_expected_break:
            summary_parts.append(f"{n_expected_break} 项预期破坏声明")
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

    if is_v3_plan(norm):
        expected_breaks = norm.get("expected_breaks")
        if isinstance(expected_breaks, list) and len(expected_breaks) > 0:
            seen_eb_ids: set[str] = set()
            for eb_idx, eb in enumerate(expected_breaks):
                bid, target, reason, eb_leaves = _extract_expected_break(eb_idx, eb)
                if bid in seen_eb_ids:
                    bid = f"{bid}-{eb_idx + 1}"
                seen_eb_ids.add(bid)
                checkpoints.append({
                    "id": f"expected_break:{bid}",
                    "category": "expected_break",
                    "breaking": True,
                    "title": f"[预期破坏] {target}",
                    "detail": reason,
                    "leaves": eb_leaves,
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


def _is_test_touch_path(path_part: str) -> bool:
    """判断写面路径是否指向测试目录或测试文件。"""
    if _is_test_consumer_path(path_part):
        return True
    norm = path_part.strip().replace("\\", "/")
    if norm.startswith("./"):
        norm = norm[2:]
    if not norm:
        return False
    p = PurePosixPath(norm)
    if any(seg in ("tests", "__tests__") for seg in p.parts):
        return True
    fname = p.name
    if fname.startswith("test_"):
        return True
    return fname.endswith(_TEST_TOUCH_EXTS)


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


def _check_symptom(symptom: dict, root: Path | None, lines: list[str], is_v3: bool = False) -> tuple[int, set[str]]:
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
    if is_v3:
        if anchor_test is not None:
            if not isinstance(anchor_test, dict):
                sym_errs.append("anchor_test 非字典")
            elif _is_nonempty_str(anchor_test.get("command")):
                cmd = anchor_test["command"]
    else:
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
    must_no_ok = (
        isinstance(must_no, dict)
        and isinstance(must_no.get("answer"), str)
        and must_no["answer"].strip().startswith("不会")
    )
    if is_v3 and must_no is False:
        must_no_ok = True
    if not must_no_ok:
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


def _check_domains_and_leaves(
    domains: list,
    declared_symptoms: set[str],
    lines: list[str],
    is_v3: bool = False,
    root: Path | None = None,
    allow_test_touches: bool = False,
) -> tuple[int, set[str], set[str]]:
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
            touches = leaf.get("touches")
            if is_v3:
                if (
                    not _is_nonempty_str(lid)
                    or not _is_nonempty_str(leaf.get("goal"))
                    or not _is_nonempty_str_list(touches)
                    or (anchors is not None and not isinstance(anchors, dict))
                ):
                    missing_fields.append(full_id)
                if "weight" in leaf and leaf["weight"] is not None:
                    w = leaf["weight"]
                    if isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or w <= 0:
                        missing_fields.append(f"{full_id}.weight")
            else:
                if (
                    not _is_nonempty_str(lid)
                    or not _is_nonempty_str(leaf.get("goal"))
                    or not _is_nonempty_str_list(touches)
                    or not _is_nonempty_str(verify)
                    or not isinstance(anchors, dict)
                ):
                    missing_fields.append(full_id)

            sids = leaf.get("symptom_ids")
            if not _is_nonempty_str_list(sids) or (declared_symptoms and any(s.strip() not in declared_symptoms for s in sids)):
                orphan_leaves.append(full_id)

            check_anchors = isinstance(anchors, dict) and (
                not is_v3
                or bool(anchors.get("pos"))
                or bool(anchors.get("neg"))
                or _is_nonempty_str(anchors.get("consumer"))
            )
            if check_anchors:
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

            if is_v3 and isinstance(touches, list):
                unique_touches: set[str] = set()
                for t in touches:
                    if not isinstance(t, str):
                        continue
                    ts = t.strip()
                    if not ts:
                        continue
                    norm_t = ts.replace("\\", "/")
                    if norm_t.startswith("./"):
                        norm_t = norm_t[2:]
                    unique_touches.add(norm_t)
                    if ts.endswith("/") or ts in (".", "./") or (root is not None and (root / ts).is_dir()):
                        bad += fail(
                            lines,
                            f"plan:叶 {full_id} touches 禁止目录前缀 {t}，须按具体单文件分叶 (✗R44)",
                            "plan:写面禁止目录前缀",
                        )
                    if not allow_test_touches and _is_test_touch_path(t):
                        bad += fail(
                            lines,
                            f"plan:叶 {full_id} touches 含测试文件 {t}，v3 即焚验证须置于仓外 Sandbox_ephemeral/harness/ (✗R45)",
                            "plan:生产树禁驻留测试",
                        )
                if len(unique_touches) > 1 and not _is_nonempty_str(leaf.get("atomic_reason")):
                    bad += fail(
                        lines,
                        f"plan:叶 {full_id} 含 {len(touches)} 个文件却未按文件分叶且缺 atomic_reason (✗R44)",
                        "plan:单叶多文件未声明",
                    )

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


def _check_dependencies(
    plan: dict,
    domains: list,
    all_domain_ids: set[str],
    all_leaf_ids: set[str],
    lines: list[str],
    is_v3: bool = False,
) -> int:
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
            if is_v3 and len(d_deps) > 0:
                bad += fail(
                    lines,
                    f"plan:域 {dom_id} 禁止声明域级粗粒度 depends_on ({d_deps})，须按叶在 leaf.depends_on 编排 (✗R44)",
                    "plan:禁止整域粗依赖",
                )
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

    v3 = is_v3_plan(plan)
    root = _resolve_repo_root(repo_root, change_dir)

    declared_symptoms: set[str] = set()
    symptom = plan.get("symptom")
    if isinstance(symptom, dict) and symptom:
        s_bad, declared_symptoms = _check_symptom(symptom, root, lines, is_v3=v3)
        bad += s_bad

    all_domain_ids: set[str] = set()
    all_leaf_ids: set[str] = set()
    domains = plan.get("domains")
    if isinstance(domains, list) and len(domains) > 0:
        d_bad, all_domain_ids, all_leaf_ids = _check_domains_and_leaves(
            domains,
            declared_symptoms,
            lines,
            is_v3=v3,
            root=root,
            allow_test_touches=bool(plan.get("allow_test_touches", False)),
        )
        bad += d_bad

    contracts = plan.get("contracts")
    if isinstance(contracts, list) and len(contracts) > 0:
        bad += _check_contracts(contracts, all_leaf_ids, lines)

    if isinstance(domains, list) and len(domains) > 0:
        bad += _check_dependencies(plan, domains, all_domain_ids, all_leaf_ids, lines, is_v3=v3)

    bad += _check_adrs_and_architecture(plan.get("adrs"), plan.get("architecture"), lines)
    bad += _check_core_logic(plan.get("core_logic"), lines)
    if isinstance(domains, list) and len(domains) > 0:
        bad += _check_delta_leaf_mapping(plan, all_leaf_ids, lines)

    if bad:
        return 1, lines
    ok(lines, f"plan:{plan.get('change', '-')} 规划校验通过", "plan:校验通过")
    return 0, lines


_ARCHIFY_ID_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*\Z")
_ARCHIFY_UNSAFE_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_OP_TO_ARCHIFY_CHANGE = {
    "add": "added",
    "modify": "modified",
    "remove": "removed",
    "keep": "unchanged",
}
_COMP_DATABASE_RE = re.compile(r"(storage|database|\bdb\b|_db|db_|state|ledger|store)")
_COMP_FRONTEND_RE = re.compile(r"(\bui\b|_ui|ui_|view|html|web|frontend|console)")
_COMP_SECURITY_RE = re.compile(r"(guard|auth|fence|security|gate|verify|verdict|antipattern)")
_COMP_BUS_RE = re.compile(r"(bus|queue|event|channel)")
_WRITE_OP_TOKENS = ("write", "mutate", "delete", "remove", "set", "put", "update", "append", "create")


def safe_archify_id(raw_id: str) -> str:
    """将实体 ID 规范化为满足 Archify 正则且长度 <= 80 的确定性 ID。"""
    text = str(raw_id)
    if _ARCHIFY_ID_RE.match(text) and len(text) <= 64:
        return text
    prefix = _ARCHIFY_UNSAFE_RE.sub("_", text).strip("_")
    if not prefix:
        prefix = "id"
    elif not ("a" <= prefix[0] <= "z" or "A" <= prefix[0] <= "Z"):
        prefix = f"id_{prefix}"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]
    prefix = prefix[:69].rstrip("_-") or "id"
    return f"{prefix}_{digest}"


def _norm_rel_path(path: str) -> str:
    norm = str(path or "").replace("\\", "/").strip()
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.rstrip("/")


def _sha256_file_hex(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _file_sha256_or_absent(path: Path) -> str:
    return _sha256_file_hex(path) if path.is_file() else "__ABSENT__"


def _git_output(repo_path: Path, args: list[str]) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_path), *args],
            capture_output=True,
            text=True,
        )
    except OSError:
        return False, ""
    if proc.returncode != 0:
        return False, ""
    return True, proc.stdout


def _candidate_changed_files_for_tree(
    repo_path: Path,
    base_commit: str,
    exclude_rel_cdir: str = "",
    git_top: Path | None = None,
) -> list[str]:
    resolved_repo = repo_path.resolve()
    top = git_top.resolve() if git_top is not None else resolved_repo
    sub_prefix = ""
    try:
        rel_sub = resolved_repo.relative_to(top).as_posix()
        if rel_sub and rel_sub != ".":
            sub_prefix = _norm_rel_path(rel_sub)
    except ValueError:
        top = resolved_repo
        sub_prefix = ""

    rel_cdir = _norm_rel_path(exclude_rel_cdir)
    if sub_prefix and (rel_cdir == sub_prefix or rel_cdir.startswith(sub_prefix + "/")):
        rel_cdir = rel_cdir[len(sub_prefix):].lstrip("/")

    scope_args = ["--", sub_prefix] if sub_prefix else []
    changed: set[str] = set()
    for git_args in (
        ["-c", "core.quotePath=false", "diff", "--name-only", base_commit, *scope_args],
        ["-c", "core.quotePath=false", "ls-files", "--others", "--exclude-standard", *scope_args],
    ):
        ok_out, raw_out = _git_output(top, git_args)
        if not ok_out:
            continue
        for raw in raw_out.splitlines():
            rel = _norm_rel_path(raw.strip().strip('"'))
            if sub_prefix:
                if rel == sub_prefix:
                    rel = ""
                elif rel.startswith(sub_prefix + "/"):
                    rel = rel[len(sub_prefix) + 1 :]
                else:
                    continue
            if rel:
                changed.add(rel)
    filtered: list[str] = []
    for rel in sorted(changed):
        if "__pycache__" in rel.split("/") or rel.endswith((".pyc", ".DS_Store")):
            continue
        if rel_cdir and (rel == rel_cdir or rel.startswith(rel_cdir + "/")):
            continue
        filtered.append(rel)
    return filtered


def compute_cand_tree_sha256(repo_root, base_commit: str, exclude_rel_cdir: str = "") -> str:
    """对工作树相对 base_commit 的文件状态计算确定性 SHA-256（与 ephemeral_engine 同源）。"""
    base = str(base_commit or "").strip()
    if not base or base == "NONE" or not repo_root:
        return "NONE"
    repo_path = Path(repo_root).resolve()
    if not repo_path.is_dir():
        return "NONE"
    top_ok, top_out = _git_output(repo_path, ["rev-parse", "--show-toplevel"])
    if not top_ok or not top_out.strip():
        return "NONE"
    git_top = Path(top_out.strip()).resolve()
    changed = _candidate_changed_files_for_tree(
        repo_path,
        base,
        exclude_rel_cdir=exclude_rel_cdir,
        git_top=git_top,
    )
    h = hashlib.sha256()
    h.update((base + "\n").encode("utf-8"))
    for rel in changed:
        tok = _file_sha256_or_absent(repo_path / rel)
        h.update(f"{rel}\0{tok}\n".encode("utf-8"))
    return h.hexdigest()


def _resolve_truth_repo_root(repo_root, cdir: Path) -> Path:
    if repo_root is not None:
        return Path(repo_root).resolve()
    for parent in (cdir, *cdir.parents):
        if parent.name == "changes" and parent.parent.name == "openspec" and parent.parent.parent != parent.parent:
            return parent.parent.parent.resolve()
    if cdir.is_dir():
        git_ok, git_top = _git_output(cdir, ["rev-parse", "--show-toplevel"])
        if git_ok and git_top.strip():
            return Path(git_top.strip()).resolve()
    return cdir.parent.resolve()


def _read_json_dict(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def compute_truth_envelope(change_dir, plan=None, repo_root=None) -> dict:
    """计算 6 键真源信封字典，缺省外部制品或非 Git 目录记为 NONE。"""
    cdir = Path(change_dir).resolve()
    plan_obj = load_plan(cdir) if plan is None else plan
    plan_sha = semantic_hash(plan_obj)
    ack_dig = review_ack_digest(plan_obj)

    repo = _resolve_truth_repo_root(repo_root, cdir)
    osmp_dir = cdir / ".osmp"
    lock_path = osmp_dir / "plan.lock.json"
    probe_path = osmp_dir / "probe.json"
    ce_path = osmp_dir / "counterexamples.json"

    lock_doc = _read_json_dict(lock_path)
    probe_doc = _read_json_dict(probe_path)

    base_commit = "NONE"
    for cand in (lock_doc.get("base_commit"), probe_doc.get("base_commit")):
        if _is_nonempty_str(cand) and cand.strip() != "NONE":
            base_commit = cand.strip()
            break
    if base_commit == "NONE" and repo.is_dir():
        head_ok, head_out = _git_output(repo, ["rev-parse", "HEAD"])
        if head_ok and head_out.strip():
            base_commit = head_out.strip()

    probe_sha = _sha256_file_hex(probe_path) if probe_path.is_file() else "NONE"
    ce_sha = _sha256_file_hex(ce_path) if ce_path.is_file() else "NONE"

    rel_cdir = ""
    try:
        rel_cdir = cdir.relative_to(repo).as_posix()
    except ValueError:
        rel_cdir = ""
    cand_sha = (
        compute_cand_tree_sha256(repo, base_commit, exclude_rel_cdir=rel_cdir)
        if base_commit != "NONE"
        else "NONE"
    )

    return {
        "plan_semantic_sha256": plan_sha,
        "ack_digest": ack_dig,
        "base_commit": base_commit,
        "probe_sha256": probe_sha,
        "cand_tree_sha256": cand_sha,
        "counterexamples_sha256": ce_sha,
    }


def _archify_component_type(mod: dict) -> str:
    text = f"{mod.get('id', '')} {mod.get('path_prefix', '')} {mod.get('role', '')}".lower()
    if _COMP_DATABASE_RE.search(text):
        return "database"
    if _COMP_FRONTEND_RE.search(text):
        return "frontend"
    if _COMP_SECURITY_RE.search(text):
        return "security"
    if _COMP_BUS_RE.search(text):
        return "messagebus"
    return "backend"


def _format_module_detail(mod: dict) -> str:
    parts = [
        f"id={mod.get('id', '')}",
        f"op={mod.get('op', 'keep')}",
        f"path_prefix={mod.get('path_prefix', '')}",
        f"role={mod.get('role', '')}",
    ]
    mod_leaves = [str(x) for x in (mod.get("leaves") or []) if _is_nonempty_str(x)]
    if mod_leaves:
        parts.append(f"leaves={','.join(mod_leaves)}")
    for port in mod.get("ports") or []:
        if not isinstance(port, dict):
            continue
        syms = ",".join(str(s) for s in (port.get("symbols") or []) if _is_nonempty_str(s))
        p_leaves = ",".join(str(x) for x in (port.get("leaves") or []) if _is_nonempty_str(x))
        parts.append(
            f"port[{port.get('name', '')}]: op={port.get('op', 'keep')} "
            f"breaking={bool(port.get('breaking'))} signature={port.get('signature', '')} "
            f"symbols={syms} leaves={p_leaves}"
        )
    return "\n".join(parts)


def _compact_archify_sublabel(mod: dict) -> str:
    raw_path = _clean_text(mod.get("path_prefix"))
    if raw_path:
        if len(raw_path) <= 14:
            return raw_path
        base = raw_path.rsplit("/", 1)[-1]
        if len(base) <= 14:
            return base
        stem = base.rsplit(".", 1)[0]
        if len(stem) <= 14:
            return stem
    role = _clean_text(mod.get("role"))
    if role:
        return role[:10] if len(role) > 10 else role
    return ""


def _build_archify_component(mod: dict, include_change: bool, snapshot_side: str = "merged") -> dict:
    raw_id = str(mod.get("id") or "")
    mod_op = str(mod.get("op") or "keep")
    ports = [p for p in (mod.get("ports") or []) if isinstance(p, dict)]
    has_breaking = any(bool(p.get("breaking")) for p in ports)
    comp: dict = {
        "id": safe_archify_id(raw_id),
        "type": _archify_component_type(mod),
        "label": raw_id or safe_archify_id(raw_id),
        "detail": _format_module_detail(mod),
    }
    sublabel = _compact_archify_sublabel(mod)
    if sublabel:
        comp["sublabel"] = sublabel
    if snapshot_side == "base":
        if mod_op == "modify":
            comp["tag"] = "baseline"
        elif mod_op == "remove":
            comp["tag"] = "remove"
    elif snapshot_side == "head":
        if has_breaking:
            comp["tag"] = "breaking"
        elif mod_op == "modify":
            comp["tag"] = "modified"
        elif mod_op == "add":
            comp["tag"] = "add"
    else:
        if has_breaking:
            comp["tag"] = "breaking"
        elif mod_op != "keep":
            comp["tag"] = mod_op
    if include_change:
        comp["change"] = _OP_TO_ARCHIFY_CHANGE.get(mod_op, "unchanged")
    return comp


def _placeholder_component() -> dict:
    return {
        "id": safe_archify_id("empty_topology_placeholder"),
        "type": "backend",
        "label": "(no modules)",
        "detail": "topology snapshot contains zero modules in this state",
    }


def _edge_variant(
    edge_op: str,
    src_mod: dict | None,
    dst_mod: dict | None,
    is_implicit: bool = False,
    snapshot_side: str = "merged",
) -> str:
    if is_implicit:
        return "dashed"
    is_sec = (
        (dst_mod is not None and _archify_component_type(dst_mod) == "security")
        or (src_mod is not None and _archify_component_type(src_mod) == "security")
    )
    if snapshot_side == "base":
        if edge_op == "modify":
            return "dashed" if is_sec else "default"
        return "security" if is_sec else "default"
    if snapshot_side == "head":
        if edge_op in ("add", "modify"):
            return "security" if is_sec else "emphasis"
        return "security" if is_sec else "default"
    if is_sec:
        return "security"
    if edge_op in ("add", "modify"):
        return "emphasis"
    return "default"


def _build_archify_connection(
    edge: dict,
    edge_id: str,
    mod_by_id: dict[str, dict],
    include_change: bool,
    snapshot_side: str = "merged",
) -> dict:
    src = str(edge.get("from") or "")
    dst = str(edge.get("to") or "")
    contract = str(edge.get("contract") or "")
    eop = str(edge.get("op") or "keep")
    reason = str(edge.get("reason") or "")
    leaves = ",".join(str(x) for x in (edge.get("leaves") or []) if _is_nonempty_str(x))
    conn: dict = {
        "id": edge_id,
        "from": safe_archify_id(src),
        "to": safe_archify_id(dst),
        "variant": _edge_variant(eop, mod_by_id.get(src), mod_by_id.get(dst), snapshot_side=snapshot_side),
        "detail": f"{src} -> {dst} | contract={contract} | op={eop} | reason={reason} | leaves={leaves}",
    }
    # 完整契约名与说明置入 detail，避免自动布局长边标签与节点重叠
    if include_change:
        conn["change"] = _OP_TO_ARCHIFY_CHANGE.get(eop, "unchanged")
    return conn


def _assign_edge_ids(edges: list[dict]) -> list[tuple[str, dict]]:
    seen: set[str] = set()
    assigned: list[tuple[str, dict]] = []
    for idx, edge in enumerate(edges):
        src = str(edge.get("from") or "")
        dst = str(edge.get("to") or "")
        contract = str(edge.get("contract") or "")
        base_id = safe_archify_id(f"edge_{src}_{dst}_{contract}")
        if base_id in seen:
            base_id = safe_archify_id(f"edge_{src}_{dst}_{contract}_{idx}")
        seen.add(base_id)
        assigned.append((base_id, edge))
    return assigned


def _map_symbol_to_module(
    sym_id: str,
    sym_file: str,
    modules: list[dict],
    explicit_sym_map: dict[str, str],
) -> str | None:
    if sym_id in explicit_sym_map:
        return explicit_sym_map[sym_id]
    if ":" in sym_id:
        _, sym_name = sym_id.rsplit(":", 1)
        if sym_name in explicit_sym_map:
            return explicit_sym_map[sym_name]
    file_norm = _norm_rel_path(sym_file or (sym_id.split(":", 1)[0] if ":" in sym_id else ""))
    if not file_norm:
        return None
    best_mod: str | None = None
    best_len = -1
    for mod in modules:
        prefix = _norm_rel_path(str(mod.get("path_prefix") or ""))
        if not prefix:
            continue
        if file_norm == prefix or file_norm.startswith(prefix + "/"):
            if len(prefix) > best_len:
                best_len = len(prefix)
                best_mod = str(mod.get("id") or "")
    return best_mod or None


def _derive_implicit_probe_edges(
    modules: list[dict],
    declared_edges: list[dict],
    probe: dict | None,
) -> list[dict]:
    if not isinstance(probe, dict):
        return []
    graph = probe.get("graph")
    if not isinstance(graph, dict):
        return []

    explicit_sym_map: dict[str, str] = {}
    for mod in modules:
        mid = str(mod.get("id") or "")
        if not mid:
            continue
        for port in mod.get("ports") or []:
            if not isinstance(port, dict):
                continue
            for sym in port.get("symbols") or []:
                if _is_nonempty_str(sym):
                    explicit_sym_map.setdefault(sym.strip(), mid)

    sym_to_file: dict[str, str] = {}
    for item in graph.get("symbols") or []:
        if isinstance(item, dict) and _is_nonempty_str(item.get("id")):
            sym_to_file[item["id"].strip()] = str(item.get("file") or "")

    def resolve_mod(sym_id: str) -> str | None:
        return _map_symbol_to_module(sym_id, sym_to_file.get(sym_id, ""), modules, explicit_sym_map)

    implicit: list[dict] = []
    seen_keys: set[tuple[str, str, str, str]] = set()

    channel_entries: dict[str, list[tuple[str, str, str]]] = {}
    for rw in graph.get("state_rw") or []:
        if not isinstance(rw, dict):
            continue
        sym_id = str(rw.get("symbol") or "").strip()
        channel = str(rw.get("channel") or "").strip()
        op = str(rw.get("op") or "").strip().lower()
        if not sym_id or not channel:
            continue
        mid = resolve_mod(sym_id)
        if not mid:
            continue
        channel_entries.setdefault(channel, []).append((mid, op, sym_id))

    for channel in sorted(channel_entries):
        entries = channel_entries[channel]
        mods_in_channel = sorted({m for m, _, _ in entries})
        if len(mods_in_channel) < 2:
            continue
        writers: dict[str, list[str]] = {}
        readers: dict[str, list[str]] = {}
        for mid, op, sym_id in entries:
            is_write = any(tok in op for tok in _WRITE_OP_TOKENS)
            target = writers if is_write else readers
            target.setdefault(mid, [])
            if sym_id not in target[mid]:
                target[mid].append(sym_id)
        pairs: list[tuple[str, str]] = []
        if writers and readers:
            for wm in sorted(writers):
                for rm in sorted(readers):
                    if wm != rm:
                        pairs.append((wm, rm))
        if not pairs:
            for i, m1 in enumerate(mods_in_channel):
                for m2 in mods_in_channel[i + 1:]:
                    pairs.append((m1, m2))
        for src_m, dst_m in sorted(set(pairs)):
            key = ("state_rw", src_m, dst_m, channel)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            implicit.append({
                "id": safe_archify_id(f"probe_state_{src_m}_{dst_m}_{channel}"),
                "from": src_m,
                "to": dst_m,
                "channel": channel,
                "kind": "state_rw",
                "writer_symbols": sorted(writers.get(src_m, [])),
                "reader_symbols": sorted(readers.get(dst_m, [])),
                "source": "probe",
            })

    declared_active = {
        (str(e.get("from") or ""), str(e.get("to") or ""))
        for e in declared_edges
        if e.get("op") != "remove"
    }
    for raw_edge in graph.get("call_edges") or []:
        if not isinstance(raw_edge, (list, tuple)) or len(raw_edge) != 2:
            continue
        src_sym, dst_sym = str(raw_edge[0] or "").strip(), str(raw_edge[1] or "").strip()
        src_m = resolve_mod(src_sym)
        dst_m = resolve_mod(dst_sym)
        if not src_m or not dst_m or src_m == dst_m:
            continue
        if (src_m, dst_m) in declared_active:
            continue
        chan = f"call:{src_sym}->{dst_sym}"
        key = ("call_edge", src_m, dst_m, chan)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        implicit.append({
            "id": safe_archify_id(f"probe_call_{src_m}_{dst_m}_{chan}"),
            "from": src_m,
            "to": dst_m,
            "channel": chan,
            "kind": "call_edge",
            "writer_symbols": [src_sym],
            "reader_symbols": [dst_sym],
            "source": "probe",
        })

    return implicit


def _build_implicit_connection(imp: dict) -> dict:
    src = imp["from"]
    dst = imp["to"]
    chan = imp["channel"]
    kind = imp["kind"]
    w_syms = ",".join(imp.get("writer_symbols") or [])
    r_syms = ",".join(imp.get("reader_symbols") or [])
    return {
        "id": imp["id"],
        "from": safe_archify_id(src),
        "to": safe_archify_id(dst),
        "variant": "dashed",
        "change": "added",
        "detail": (
            f"probe implicit {kind}: {src} -> {dst} | channel={chan} "
            f"| writers={w_syms} | readers={r_syms}"
        ),
    }


def _build_archify_spec(
    title: str,
    output_name: str,
    components: list[dict],
    connections: list[dict],
) -> dict:
    comp_list = list(components) if components else [_placeholder_component()]
    comp_ids = {c["id"] for c in comp_list}
    valid_conns = [c for c in connections if c["from"] in comp_ids and c["to"] in comp_ids]
    spec: dict = {
        "schema_version": 1,
        "diagram_type": "architecture",
        "meta": {
            "title": title,
            "output": output_name,
        },
        "layout": {
            "mode": "auto",
        },
        "components": comp_list,
    }
    if valid_conns:
        spec["connections"] = valid_conns
    return spec


def _count_ops(items: list[dict]) -> dict[str, int]:
    buckets = {"added": 0, "modified": 0, "removed": 0, "keep": 0}
    for item in items:
        if not isinstance(item, dict):
            continue
        op = str(item.get("op") or "keep")
        if op == "add":
            buckets["added"] += 1
        elif op == "modify":
            buckets["modified"] += 1
        elif op == "remove":
            buckets["removed"] += 1
        else:
            buckets["keep"] += 1
    return buckets


def _build_one_hop_subgraphs(
    change_name: str,
    modules: list[dict],
    mod_by_id: dict[str, dict],
    assigned_edges: list[tuple[str, dict]],
    implicit_edges: list[dict],
    state_ownership: list[dict],
) -> list[dict]:
    changed_mods: set[str] = set()
    for mod in modules:
        mid = str(mod.get("id") or "")
        if not mid:
            continue
        if mod.get("op", "keep") != "keep":
            changed_mods.add(mid)
            continue
        if any(isinstance(p, dict) and (p.get("op", "keep") != "keep" or p.get("breaking")) for p in (mod.get("ports") or [])):
            changed_mods.add(mid)
    for st in state_ownership:
        if isinstance(st, dict) and st.get("op", "keep") != "keep":
            owner = str(st.get("owner_module") or "")
            if owner in mod_by_id:
                changed_mods.add(owner)
    for _, edge in assigned_edges:
        if edge.get("op", "keep") != "keep":
            for end in (str(edge.get("from") or ""), str(edge.get("to") or "")):
                if end in mod_by_id:
                    changed_mods.add(end)
    for imp in implicit_edges:
        for end in (imp["from"], imp["to"]):
            if end in mod_by_id:
                changed_mods.add(end)

    if not changed_mods:
        return []

    adj: dict[str, set[str]] = {mid: set() for mid in mod_by_id}
    for _, edge in assigned_edges:
        src, dst = str(edge.get("from") or ""), str(edge.get("to") or "")
        if src in adj and dst in adj and src != dst:
            adj[src].add(dst)
            adj[dst].add(src)
    for imp in implicit_edges:
        src, dst = imp["from"], imp["to"]
        if src in adj and dst in adj and src != dst:
            adj[src].add(dst)
            adj[dst].add(src)

    visited: set[str] = set()
    components: list[list[str]] = []
    for seed in sorted(changed_mods):
        if seed in visited:
            continue
        queue = [seed]
        visited.add(seed)
        comp: list[str] = []
        while queue:
            cur = queue.pop(0)
            comp.append(cur)
            for nxt in sorted(adj.get(cur, ())):
                if nxt in changed_mods and nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        components.append(sorted(comp))

    subgraphs: list[dict] = []
    for comp_changed in components:
        changed_set = set(comp_changed)
        neighbor_set: set[str] = set()
        for mid in comp_changed:
            for nxt in adj.get(mid, ()):
                if nxt not in changed_set:
                    neighbor_set.add(nxt)
        neighbors = sorted(neighbor_set)
        sub_node_ids = sorted(changed_set | neighbor_set)
        sub_node_set = set(sub_node_ids)

        sub_id = safe_archify_id(f"subgraph_{'_'.join(comp_changed)}")
        sub_comps = [_build_archify_component(mod_by_id[mid], include_change=True) for mid in sub_node_ids]
        sub_conns: list[dict] = []
        for edge_id, edge in assigned_edges:
            src, dst = str(edge.get("from") or ""), str(edge.get("to") or "")
            if src in sub_node_set and dst in sub_node_set and (src in changed_set or dst in changed_set):
                sub_conns.append(_build_archify_connection(edge, edge_id, mod_by_id, include_change=True))
        sub_implicit: list[str] = []
        for imp in implicit_edges:
            src, dst = imp["from"], imp["to"]
            if src in sub_node_set and dst in sub_node_set and (src in changed_set or dst in changed_set):
                sub_conns.append(_build_implicit_connection(imp))
                if imp["channel"] not in sub_implicit:
                    sub_implicit.append(imp["channel"])
        sub_implicit.sort()
        title = f"{change_name} 1-Hop: {', '.join(comp_changed)}"
        sub_spec = _build_archify_spec(
            title=title,
            output_name=f"{sub_id}.architecture.html",
            components=sub_comps,
            connections=sub_conns,
        )
        subgraphs.append({
            "id": sub_id,
            "title": title,
            "changed_modules": comp_changed,
            "neighbor_modules": neighbors,
            "implicit_channels": sub_implicit,
            "archify_spec": sub_spec,
        })
    return subgraphs


def build_canonical_review_projection(
    plan: dict,
    probe: dict = None,
    git_diff: dict = None,
    counterexamples: dict = None,
) -> dict:
    """构建面向 Archify 控制台的规范化无损审阅投影字典。"""
    norm = normalize_plan(plan)
    change_name = str(norm.get("change") or "")
    why = str(norm.get("why") or "")
    plan_sha = semantic_hash(norm)
    ack_dig = review_ack_digest(norm)
    units = derive_review_units(norm)
    checkpoints = derive_review_checkpoints(norm)

    unit_bijection_map: dict[str, dict] = {
        u["unit_id"]: {
            "unit_id": u["unit_id"],
            "panel_id": safe_archify_id(f"panel_{u['unit_id']}"),
            "kind": u["kind"],
            "title": u["title"],
            "high_risk": bool(u.get("high_risk")),
            "checkpoint_ids": list(u["checkpoint_ids"]),
            "leaves": list(u["leaves"]),
        }
        for u in units
    }

    arch = norm.get("architecture") if isinstance(norm.get("architecture"), dict) else {}
    modules = [m for m in (arch.get("modules") or []) if isinstance(m, dict) and _is_nonempty_str(m.get("id"))]
    mod_by_id = {str(m["id"]): m for m in modules}
    declared_edges = [
        e for e in (arch.get("edges") or [])
        if isinstance(e, dict) and _is_nonempty_str(e.get("from")) and _is_nonempty_str(e.get("to"))
    ]
    state_ownership = [s for s in (arch.get("state_ownership") or []) if isinstance(s, dict)]
    assigned_edges = _assign_edge_ids(declared_edges)
    implicit_edges = _derive_implicit_probe_edges(modules, declared_edges, probe)

    base_mod_ids = {str(m["id"]) for m in modules if m.get("op", "keep") in ("keep", "modify", "remove")}
    head_mod_ids = {str(m["id"]) for m in modules if m.get("op", "keep") in ("keep", "modify", "add")}

    base_comps = [_build_archify_component(m, include_change=False, snapshot_side="base") for m in modules if str(m["id"]) in base_mod_ids]
    head_comps = [_build_archify_component(m, include_change=False, snapshot_side="head") for m in modules if str(m["id"]) in head_mod_ids]
    merged_comps = [_build_archify_component(m, include_change=True, snapshot_side="merged") for m in modules]

    base_conns = [
        _build_archify_connection(e, eid, mod_by_id, include_change=False, snapshot_side="base")
        for eid, e in assigned_edges
        if e.get("op", "keep") in ("keep", "modify", "remove")
        and str(e["from"]) in base_mod_ids
        and str(e["to"]) in base_mod_ids
    ]
    head_conns = [
        _build_archify_connection(e, eid, mod_by_id, include_change=False, snapshot_side="head")
        for eid, e in assigned_edges
        if e.get("op", "keep") in ("keep", "modify", "add")
        and str(e["from"]) in head_mod_ids
        and str(e["to"]) in head_mod_ids
    ]
    merged_conns = [
        _build_archify_connection(e, eid, mod_by_id, include_change=True)
        for eid, e in assigned_edges
    ] + [_build_implicit_connection(imp) for imp in implicit_edges]

    base_spec = _build_archify_spec(
        title=f"{change_name} — Base Architecture",
        output_name="base.architecture.html",
        components=base_comps,
        connections=base_conns,
    )
    head_spec = _build_archify_spec(
        title=f"{change_name} — Head Architecture",
        output_name="head.architecture.html",
        components=head_comps,
        connections=head_conns,
    )
    merged_spec = _build_archify_spec(
        title=f"{change_name} — Merged Architecture",
        output_name="merged.architecture.html",
        components=merged_comps,
        connections=merged_conns,
    )

    one_hop_subgraphs = _build_one_hop_subgraphs(
        change_name=change_name,
        modules=modules,
        mod_by_id=mod_by_id,
        assigned_edges=assigned_edges,
        implicit_edges=implicit_edges,
        state_ownership=state_ownership,
    )

    adrs = [a for a in (norm.get("adrs") or []) if isinstance(a, dict)]
    core_logic = norm.get("core_logic") if isinstance(norm.get("core_logic"), dict) else {}
    sequences = [s for s in (core_logic.get("sequences") or []) if isinstance(s, dict)]
    state_machines = [s for s in (core_logic.get("state_machines") or []) if isinstance(s, dict)]
    domains = [d for d in (norm.get("domains") or []) if isinstance(d, dict)]
    all_leaves: list[dict] = []
    for dom in domains:
        dom_id = str(dom.get("id") or "")
        for leaf in dom.get("leaves") or []:
            if isinstance(leaf, dict):
                all_leaves.append({
                    "domain_id": dom_id,
                    "full_id": f"{dom_id}#{leaf.get('id', '')}",
                    "goal": leaf.get("goal", ""),
                    "depends_on": list(leaf.get("depends_on") or []),
                    "touches": list(leaf.get("touches") or []),
                    "verify": leaf.get("verify", ""),
                    "symptom_ids": list(leaf.get("symptom_ids") or []),
                })

    ce_doc = counterexamples if isinstance(counterexamples, dict) else {}
    hard_blocks = [hb for hb in (ce_doc.get("hard_blocks") or []) if isinstance(hb, dict)]
    soft_ces = [ce for ce in (ce_doc.get("counterexamples") or []) if isinstance(ce, dict)]

    summary_buckets = {
        "components": _count_ops(modules),
        "connections": _count_ops(declared_edges),
        "state_ownership": _count_ops(state_ownership),
        "implicit_probe_edges": len(implicit_edges),
        "adrs": len(adrs),
        "sequences": len(sequences),
        "state_machines": len(state_machines),
        "leaves": len(all_leaves),
        "stage_b_hard_blocks": len(hard_blocks),
        "stage_b_soft_counterexamples": len(soft_ces),
    }

    attention_slices: list[dict] = []

    for idx, hb in enumerate(hard_blocks):
        hb_id = str(hb.get("id") or f"hb-{idx}")
        attention_slices.append({
            "slice_id": safe_archify_id(f"slice_hb_{hb_id}"),
            "kind": "stage_b_hard_block",
            "priority": 1,
            "title": f"Stage-B Hard Block {hb_id}: {hb.get('code', '')}".strip(),
            "detail": str(hb.get("message") or ""),
            "item": copy.deepcopy(hb),
            "leaves": [],
        })

    for idx, ce in enumerate(soft_ces):
        ce_id = str(ce.get("id") or f"ce-{idx}")
        attention_slices.append({
            "slice_id": safe_archify_id(f"slice_ce_{ce_id}"),
            "kind": "stage_b_counterexample",
            "priority": 2,
            "title": f"Stage-B Counterexample {ce_id}: {ce.get('kind', '')}".strip(),
            "detail": str(ce.get("summary") or ""),
            "item": copy.deepcopy(ce),
            "leaves": [],
        })

    arch_unit = unit_bijection_map.get("unit:architecture:diff")
    for sub in one_hop_subgraphs:
        entry: dict = {
            "slice_id": safe_archify_id(f"slice_{sub['id']}"),
            "kind": "architecture_subgraph",
            "priority": 3,
            "subgraph_id": sub["id"],
            "title": sub["title"],
            "detail": (
                f"changed={','.join(sub['changed_modules'])} | "
                f"neighbors={','.join(sub['neighbor_modules'])} | "
                f"implicit_channels={','.join(sub['implicit_channels'])}"
            ),
            "changed_modules": list(sub["changed_modules"]),
            "neighbor_modules": list(sub["neighbor_modules"]),
            "implicit_channels": list(sub["implicit_channels"]),
            "leaves": list(arch_unit["leaves"]) if arch_unit else [],
        }
        if arch_unit:
            entry["unit_id"] = arch_unit["unit_id"]
            entry["panel_id"] = arch_unit["panel_id"]
        attention_slices.append(entry)

    if arch_unit and not one_hop_subgraphs:
        attention_slices.append({
            "slice_id": safe_archify_id("slice_architecture_delta"),
            "kind": "architecture_delta",
            "priority": 3,
            "unit_id": arch_unit["unit_id"],
            "panel_id": arch_unit["panel_id"],
            "title": arch_unit["title"],
            "detail": f"state_ownership={len(state_ownership)} checkpoints={len(arch_unit['checkpoint_ids'])}",
            "leaves": list(arch_unit["leaves"]),
        })

    changed_states = [s for s in state_ownership if s.get("op", "keep") != "keep"]
    if changed_states:
        st_entry: dict = {
            "slice_id": safe_archify_id("slice_state_ownership"),
            "kind": "state_ownership",
            "priority": 3,
            "title": "State Ownership Changes",
            "detail": "; ".join(
                f"{s.get('id', '')} ({s.get('op', '')}/{s.get('kind', '')}) "
                f"owner={s.get('owner_module', '')} carrier={s.get('carrier', '')}"
                for s in changed_states
            ),
            "items": copy.deepcopy(changed_states),
            "leaves": list(arch_unit["leaves"]) if arch_unit else [],
        }
        if arch_unit:
            st_entry["unit_id"] = arch_unit["unit_id"]
            st_entry["panel_id"] = arch_unit["panel_id"]
        attention_slices.append(st_entry)

    for u in units:
        if u["kind"] == "adr":
            mapped = unit_bijection_map[u["unit_id"]]
            attention_slices.append({
                "slice_id": safe_archify_id(f"slice_{u['unit_id']}"),
                "kind": "adr",
                "priority": 4,
                "unit_id": mapped["unit_id"],
                "panel_id": mapped["panel_id"],
                "high_risk": mapped["high_risk"],
                "title": u["title"],
                "detail": u["impact_hint"],
                "leaves": list(mapped["leaves"]),
            })

    for u in units:
        if u["kind"] == "sequence":
            mapped = unit_bijection_map[u["unit_id"]]
            attention_slices.append({
                "slice_id": safe_archify_id(f"slice_{u['unit_id']}"),
                "kind": "sequence",
                "priority": 5,
                "unit_id": mapped["unit_id"],
                "panel_id": mapped["panel_id"],
                "high_risk": mapped["high_risk"],
                "title": u["title"],
                "detail": u["impact_hint"],
                "leaves": list(mapped["leaves"]),
            })

    for u in units:
        if u["kind"] == "state_machine":
            mapped = unit_bijection_map[u["unit_id"]]
            attention_slices.append({
                "slice_id": safe_archify_id(f"slice_{u['unit_id']}"),
                "kind": "state_machine",
                "priority": 6,
                "unit_id": mapped["unit_id"],
                "panel_id": mapped["panel_id"],
                "high_risk": mapped["high_risk"],
                "title": u["title"],
                "detail": u["impact_hint"],
                "leaves": list(mapped["leaves"]),
            })

    if all_leaves or git_diff:
        attention_slices.append({
            "slice_id": safe_archify_id("slice_work_orders_and_diff"),
            "kind": "work_orders_and_diff",
            "priority": 7,
            "title": "Work Orders and Diff Reference",
            "detail": f"domains={len(domains)} leaves={len(all_leaves)}",
            "leaves_detail": all_leaves,
            "git_diff": copy.deepcopy(git_diff) if git_diff is not None else {},
            "leaves": [lf["full_id"] for lf in all_leaves],
        })

    return {
        "change": change_name,
        "why": why,
        "plan_semantic_sha256": plan_sha,
        "ack_digest": ack_dig,
        "units": units,
        "checkpoints": checkpoints,
        "unit_bijection_map": unit_bijection_map,
        "base_architecture_spec": base_spec,
        "head_architecture_spec": head_spec,
        "merged_architecture_spec": merged_spec,
        "one_hop_subgraphs": one_hop_subgraphs,
        "implicit_edges": implicit_edges,
        "summary_buckets": summary_buckets,
        "attention_slices": attention_slices,
    }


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
