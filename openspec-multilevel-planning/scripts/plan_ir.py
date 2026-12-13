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
_TOP_DICT_KEYS = ("symptom", "architecture", "dataflow")
_TOP_LIST_KEYS = ("contracts", "domains")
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


def normalize_plan(raw: dict) -> dict:
    """补齐计划结构中的可选默认值并保持原有列表业务顺序，不修改入参。"""
    if not isinstance(raw, dict):
        raise ValueError("计划根对象必须为 dict")
    plan = copy.deepcopy(raw)

    arch = plan.get("architecture")
    if isinstance(arch, dict):
        for key in ("modules", "allow_edges", "forbidden_edges"):
            if arch.get(key) is None:
                arch[key] = []

    df = plan.get("dataflow")
    if isinstance(df, dict):
        for key in ("before", "after"):
            if df.get(key) is None:
                df[key] = []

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
        "architecture": norm.get("architecture"),
        "dataflow": norm.get("dataflow"),
        "contracts": norm.get("contracts"),
        "f_gates": norm.get("f_gates"),
        "domains": domains,
    }
    encoded = json.dumps(locked, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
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
        for key in _TOP_LIST_KEYS:
            val = plan.get(key)
            if not isinstance(val, list) or len(val) == 0:
                missing.append(key)
    if missing:
        return fail(lines, f"plan:顶层必填段缺失或为空: {', '.join(missing)}", "plan:顶层缺段")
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
