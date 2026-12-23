#!/usr/bin/env python3
"""反模式注册表、四要素诊断与完成期生命周期引擎（⚙ antipattern）。

用法:
  antipattern.py coverage [--registry PATH] [--rules PATH] [--anti-dir PATH]
  antipattern.py diagnose [FILES...] [--registry PATH]
  antipattern.py report <change-dir> [--log PATH ...] [--registry PATH] [--rules PATH] [--anti-dir PATH] [--name NAME]
  antipattern.py retire <change-dir> --r-id R# --rule RULE_ID --by WHO --reason WHY [--registry PATH] [--rules PATH]
  antipattern.py escalate <change-dir> --r-id R# --rule RULE_ID --to TARGET --reason WHY

判定经 verdict.py 的 fail 与 ok，每条判决带显式规则号「antipattern:<短名>」并入 rules.tsv。
"""
import argparse
import datetime
import hashlib
import os
import re
import subprocess
import sys

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPTS_DIR)
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from verdict import fail, ok  # noqa: E402

DEFAULT_REGISTRY = os.path.join(ROOT, "references", "anti-patterns", "registry.tsv")
DEFAULT_RULES = os.path.join(SCRIPTS_DIR, "rules.tsv")
DEFAULT_ANTI_DIR = os.path.join(ROOT, "references", "anti-patterns")

REGISTRY_HEAD = ["r_id", "mode", "rule_id", "mechanism", "playbook", "retire_condition"]
REPORT_HEAD = ["time", "change", "r_id", "mode", "rule_id", "current_hits", "total_hits", "quiet_runs"]
RETIRE_HEAD = ["time", "change", "r_id", "rule_id", "by", "reason", "quiet_runs"]
ESCALATE_HEAD = ["time", "change", "r_id", "rule_id", "to_target", "reason", "total_hits"]

VALID_MODES = ("enforced", "unjudged", "retired")
VALID_TARGETS = ("architecture", "types", "lint", "test", "docs", "gate")

BUILTIN_RULE_TO_R = {
    "plan:叶缺症状溯源": "R34",
    "plan:必答一问未否定": "R33",
    "plan:消费者锚指向测试": "R14",
    "plan:症状锚含mock": "R14",
    "plan:三锚不一致": "R29",
    "plan:依赖成环": "R02",
    "plan:依赖目标缺失": "R02",
    "plan:废弃字段残留": "R43",
    "plan:架构增量非法": "R43",
    "plan:核心逻辑建模缺失": "R43",
    "plan:增量缺叶映射": "R43",
    "plan:写面禁止目录前缀": "R44",
    "plan:单叶多文件未声明": "R44",
    "plan:禁止整域粗依赖": "R44",
    "plan:生产树禁驻留测试": "R45",
    "plan:核心套件契约非法": "R45",
    "compile:派生文件被手改": "R36",
    "comments:约束注释未登记": "R37",
    "comments:范围文件缺失": "R37",
    "comments:登记无效": "R37",
    "witness:缺列": "R36",
    "witness:值非法": "R36",
    "witness:测试无运行器": "R24",
    "witness:检测器含运行器": "R24",
    "witness:不可测缺理由": "R36",
    "osmp:签字快照漂移": "R29",
    "osmp:首日红缺失": "R33",
    "osmp:写面越界": "R17",
    "osmp:沙箱写面越界": "R17",
    "osmp:触犯禁止依赖边": "R02",
    "osmp:篡改锁定症状锚": "R38",
    "osmp:就绪面死锁": "R02",
    "osmp:审阅焦点未确认": "R42",
    "osmp:审阅会话令牌非法": "R42",
    "osmp:视图真源过期": "R29",
    "osmp:存在未决批注": "R42",
    "view:archify依赖缺失": "R36",
    "view:archify编译失败": "R36",
    "osmp:删除边残留依赖": "R43",
    "osmp:未声明跨模块暗边": "R43",
    "osmp:端口符号未兑现": "R43",
    "osmp:候选树驻留测试": "R45",
    "osmp:探针脚本失格": "R46",
    "osmp:切片探针漏扫": "R46",
    "osmp:双树症状未闭合": "R46",
    "osmp:变异探针失格": "R46",
    "osmp:核心套件未接CI": "R46",
    "osmp:核心套件回归未清": "R46",
    "osmp:盲对抗视野泄露": "R47",
    "osmp:基线树被篡改": "R47",
    "osmp:反例裁决非法": "R48",
    "osmp:存在未闭合反例": "R48",
    "osmp:铁律未内化落盘": "R48",
    "verify:完成报告缺失": "R39",
    "verify:完成报告哈希不符": "R41",
    "verify:完成报告缺本变更": "R39",
}

FAIL_LINE_RE = re.compile(r"^\s*FAIL\s+(.+?)\s*\[([^\[\]]+)\]\s*$")
FAIL_BARE_RE = re.compile(r"^\s*FAIL\s+(.+)$")
DIAG_HEAD_RE = re.compile(r"^\[✗(R\d+)\s*\|\s*([^\]]+)\]")
R_IN_MSG_RE = re.compile(r"✗?(R\d{2})(?!\d)")
LOC_RE = re.compile(r"([A-Za-z0-9_./-]+:\d+)")
R_FILE_RE = re.compile(r"^(R\d+)(?:-.*)?\.md$")
R_ID_RE = re.compile(r"^R\d+$")


def _scan_anti_dir(anti_dir):
    """扫描 anti_dir 下 R[0-9]*.md 文件，返回存在的 R# 编号集合。"""
    found = set()
    if not os.path.isdir(anti_dir):
        return found
    for name in sorted(os.listdir(anti_dir)):
        if not name.startswith("R"):
            continue
        match = R_FILE_RE.match(name)
        if match and os.path.isfile(os.path.join(anti_dir, name)):
            found.add(match.group(1))
    return found


def _load_rules_map(rules_path):
    """读取 rules.tsv，返回 {rule_id: negative_test}；文件不可读返回空字典。"""
    if not rules_path or not os.path.isfile(rules_path):
        return {}
    with open(rules_path, encoding="utf-8") as handle:
        raw = [line.rstrip("\n") for line in handle]
    body = [line for line in raw if line.strip() and not line.lstrip().startswith("#")]
    if not body:
        return {}
    header = [cell.strip() for cell in body[0].split("\t")]
    if header != ["rule_id", "module", "negative_test"]:
        return {}
    mapping = {}
    for line in body[1:]:
        cells = [cell.strip() for cell in line.split("\t")]
        if len(cells) == 3 and all(cells):
            mapping[cells[0]] = cells[2]
    return mapping


def _parse_registry_raw(registry_path):
    """解析 registry.tsv；返回 (表头是否有效, 行记录列表)。"""
    if not registry_path or not os.path.isfile(registry_path):
        return False, []
    with open(registry_path, encoding="utf-8") as handle:
        raw = [line.rstrip("\n") for line in handle]
    lines = [(idx, line) for idx, line in enumerate(raw, 1)
             if line.strip() and not line.lstrip().startswith("#")]
    if not lines:
        return False, []
    header = [cell.strip() for cell in lines[0][1].split("\t")]
    if header != REGISTRY_HEAD:
        return False, []
    rows = []
    for lineno, line in lines[1:]:
        cells = [cell.strip() for cell in line.split("\t")]
        rows.append((lineno, cells))
    return True, rows


def check_coverage(registry_path=None, rules_path=None, anti_dir=None):
    """校验 registry.tsv 结构、rules.tsv 映射合法性与 R01..Rmax 全量覆盖。"""
    reg_path = os.path.abspath(registry_path or DEFAULT_REGISTRY)
    rul_path = os.path.abspath(rules_path or DEFAULT_RULES)
    dir_path = os.path.abspath(anti_dir or DEFAULT_ANTI_DIR)

    lines = []
    bad = 0

    header_ok, raw_rows = _parse_registry_raw(reg_path)
    if not header_ok:
        bad += fail(lines, f"antipattern:注册表缺失或表头无效 {reg_path}", "antipattern:注册表无效")
        return (1 if bad else 0), lines

    dir_r_ids = _scan_anti_dir(dir_path)
    rules_map = _load_rules_map(rul_path)
    seen = set()
    covered = set()

    for lineno, cells in raw_rows:
        if len(cells) != 6 or any(not cell for cell in cells):
            bad += fail(lines, f"antipattern:注册表第 {lineno} 行列数或空字段非法", "antipattern:注册表无效")
            continue
        r_id, mode, rule_id, _mech, _play, _retire = cells
        if not R_ID_RE.match(r_id) or r_id not in dir_r_ids:
            bad += fail(lines, f"antipattern:注册表 {r_id} 无对应反模式文件", "antipattern:注册表无效")
            continue
        covered.add(r_id)
        if mode not in VALID_MODES:
            bad += fail(lines, f"antipattern:{r_id} mode 非法: {mode}", "antipattern:注册表无效")
            continue
        key = (r_id, mode, rule_id)
        if key in seen:
            bad += fail(lines, f"antipattern:注册表重复条目 {r_id}/{mode}/{rule_id}", "antipattern:注册表无效")
            continue
        seen.add(key)
        if mode == "unjudged" and rule_id != "-":
            bad += fail(lines, f"antipattern:{r_id} unjudged 条目 rule_id 须为 '-'", "antipattern:注册表无效")
            continue
        if mode == "enforced" and rule_id not in rules_map:
            bad += fail(lines, f"antipattern:{r_id} 规则未在 rules.tsv 登记: {rule_id}", "antipattern:规则未登记")

    missing = sorted(dir_r_ids - covered, key=lambda item: int(item[1:]))
    if missing:
        bad += fail(lines, f"antipattern:覆盖缺失 {','.join(missing)}", "antipattern:覆盖缺失")

    if bad == 0:
        ok(lines, f"antipattern:全量覆盖闭合 {len(covered)} 项", "antipattern:全量覆盖闭合")
    return (1 if bad else 0), lines


def _registry_dicts(registry_path=None):
    """为诊断与报告加载结构化注册表，返回 (rows_list, by_rule, by_r)。"""
    reg_path = os.path.abspath(registry_path or DEFAULT_REGISTRY)
    header_ok, raw_rows = _parse_registry_raw(reg_path)
    if not header_ok:
        return [], {}, {}
    rows = []
    by_rule = {}
    by_r = {}
    for _lineno, cells in raw_rows:
        if len(cells) != 6 or any(not cell for cell in cells):
            continue
        entry = dict(zip(REGISTRY_HEAD, cells))
        rows.append(entry)
        if entry["rule_id"] != "-" and entry["rule_id"] not in by_rule:
            by_rule[entry["rule_id"]] = entry
        if entry["r_id"] not in by_r:
            by_r[entry["r_id"]] = entry
    return rows, by_rule, by_r


def diagnose_lines(raw_lines, registry_path=None):
    """将 FAIL <msg> [<rule_id>] 富化为含 R#/Location/机理/处置的四要素诊断块。"""
    if isinstance(raw_lines, str):
        items = raw_lines.splitlines()
    else:
        items = []
        for item in raw_lines:
            items.extend(str(item).splitlines())

    _rows, by_rule, by_r = _registry_dicts(registry_path)
    out = []
    for line in items:
        match = FAIL_LINE_RE.match(line)
        if match:
            msg, rule_id = match.group(1).strip(), match.group(2).strip()
        else:
            bare = FAIL_BARE_RE.match(line)
            if not bare:
                continue
            msg, rule_id = bare.group(1).strip(), "-"

        entry = by_rule.get(rule_id) if rule_id != "-" else None
        r_id = entry["r_id"] if entry else None

        if r_id is None:
            r_match = R_IN_MSG_RE.search(msg)
            if r_match:
                r_id = r_match.group(1)
                entry = by_r.get(r_id)

        if r_id is None:
            r_id = BUILTIN_RULE_TO_R.get(rule_id)
            if r_id:
                entry = by_r.get(r_id)

        if r_id is None:
            out.append(line.rstrip("\n"))
            continue

        mechanism = entry["mechanism"] if entry else f"{r_id} 违反门禁契约（{rule_id}）"
        playbook = entry["playbook"] if entry else "由独立审者按对应反模式条款定位并补齐验证凭据"
        loc_match = LOC_RE.search(msg)
        location = loc_match.group(1) if loc_match else msg
        head_line = f"[✗{r_id} | {rule_id}] {msg}" + (f" [{rule_id}]" if rule_id != "-" else "")
        out.extend([
            head_line,
            f"  实证(Location): {location}",
            f"  机理(Mechanism): {mechanism}",
            f"  处置(Playbook): {playbook}",
        ])
    return out


def _read_anti_patterns_tsv(report_path):
    """读取历史 anti-patterns.tsv，返回每条有效记录的字典列表。"""
    if not os.path.isfile(report_path):
        return []
    with open(report_path, encoding="utf-8") as handle:
        raw = [line.rstrip("\n") for line in handle]
    body = [line for line in raw if line.strip() and not line.lstrip().startswith("#")]
    if not body:
        return []
    header = [cell.strip() for cell in body[0].split("\t")]
    if header != REPORT_HEAD:
        return []
    records = []
    for line in body[1:]:
        cells = [cell.strip() for cell in line.split("\t")]
        if len(cells) == len(REPORT_HEAD):
            records.append(dict(zip(REPORT_HEAD, cells)))
    return records


def _count_log_hits(logs, rows):
    """统计日志中各 (r_id, rule_id) 命中次数。"""
    rule_to_key = {}
    r_primary = {}
    all_keys = set()
    for entry in rows:
        key = (entry["r_id"], entry["rule_id"])
        all_keys.add(key)
        if entry["rule_id"] != "-" and entry["rule_id"] not in rule_to_key:
            rule_to_key[entry["rule_id"]] = key
        if entry["r_id"] not in r_primary:
            r_primary[entry["r_id"]] = key

    hits = {}
    for log_path in logs:
        with open(log_path, encoding="utf-8") as handle:
            for raw_line in handle:
                line = raw_line.rstrip("\n")
                match = FAIL_LINE_RE.match(line)
                if match:
                    msg, rule_id = match.group(1).strip(), match.group(2).strip()
                    key = rule_to_key.get(rule_id)
                    if key is None:
                        r_match = R_IN_MSG_RE.search(msg)
                        r_id = r_match.group(1) if r_match else BUILTIN_RULE_TO_R.get(rule_id)
                        key = r_primary.get(r_id) if r_id else None
                    if key is not None:
                        hits[key] = hits.get(key, 0) + 1
                    continue
                diag = DIAG_HEAD_RE.match(line.strip())
                if diag:
                    r_id, rule_id = diag.group(1).strip(), diag.group(2).strip()
                    key = (r_id, rule_id) if (r_id, rule_id) in all_keys else r_primary.get(r_id)
                    if key is not None:
                        hits[key] = hits.get(key, 0) + 1
    return hits


def report(change, logs=(), registry_path=None, rules_path=None, anti_dir=None, name=None):
    """聚合日志命中并追加 <change>/acceptance/anti-patterns.tsv，返回 (rc, lines, sha256_hex)。"""
    if isinstance(logs, (str, bytes, os.PathLike)):
        log_list = [os.fspath(logs)]
    else:
        log_list = [os.fspath(item) for item in logs]

    lines = []
    bad = 0
    for log_path in log_list:
        if not os.path.isfile(log_path):
            bad += fail(lines, f"antipattern:日志不可读 {log_path}", "antipattern:日志不可读")
    if bad:
        return 1, lines, ""

    cov_rc, cov_lines = check_coverage(
        registry_path=registry_path, rules_path=rules_path, anti_dir=anti_dir
    )
    lines.extend(cov_lines)
    if cov_rc != 0:
        return cov_rc, lines, ""

    rows, _by_rule, _by_r = _registry_dicts(registry_path)
    change_abs = os.path.abspath(change)
    report_path = os.path.join(change_abs, "acceptance", "anti-patterns.tsv")
    prev_records = _read_anti_patterns_tsv(report_path)
    prev_state = {}
    for rec in prev_records:
        try:
            prev_state[(rec["r_id"], rec["rule_id"])] = (
                int(rec["total_hits"]),
                int(rec["quiet_runs"]),
            )
        except ValueError:
            continue

    hits = _count_log_hits(log_list, rows)
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    change_label = name if name is not None else os.path.basename(change_abs)

    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    need_header = (not os.path.isfile(report_path)) or os.path.getsize(report_path) == 0
    with open(report_path, "a", encoding="utf-8") as handle:
        if need_header:
            handle.write("\t".join(REPORT_HEAD) + "\n")
        for entry in rows:
            key = (entry["r_id"], entry["rule_id"])
            prev_total, prev_quiet = prev_state.get(key, (0, 0))
            current_hits = hits.get(key, 0)
            total_hits = prev_total + current_hits
            quiet_runs = 0 if current_hits > 0 else (prev_quiet + 1)
            handle.write("\t".join([
                ts,
                change_label,
                entry["r_id"],
                entry["mode"],
                entry["rule_id"],
                str(current_hits),
                str(total_hits),
                str(quiet_runs),
            ]) + "\n")

    with open(report_path, "rb") as handle:
        sha256_hex = hashlib.sha256(handle.read()).hexdigest()

    ok(lines, f"antipattern:报告已生成 {report_path} sha256={sha256_hex}", "antipattern:报告已生成")
    return 0, lines, sha256_hex


def _verify_negative_test(rule_id, rules_path):
    """在 rules.tsv 查 rule_id 负例并在 OSMP_DEGRADE=<rule_id> 下验证其必红。"""
    rul_path = os.path.abspath(rules_path or DEFAULT_RULES)
    rules_map = _load_rules_map(rul_path)
    neg_test = rules_map.get(rule_id, "")
    parts = neg_test.split(".")
    if len(parts) < 3:
        return False, f"规则 {rule_id} 缺少有效负例登记"

    candidate_root = os.path.dirname(os.path.dirname(rul_path))
    test_rel = os.path.join(parts[0], parts[1] + ".py")
    cwd = candidate_root if os.path.isfile(os.path.join(candidate_root, test_rel)) else ROOT
    test_file = os.path.join(cwd, test_rel)
    if not os.path.isfile(test_file):
        return False, f"负例文件缺失: {test_rel}"

    with open(test_file, encoding="utf-8") as handle:
        body = handle.read()
    if re.search(rf"(?m)^\s*def {re.escape(parts[-1])}\b", body) is None:
        return False, f"负例方法未声明: {neg_test}"

    env = dict(os.environ, OSMP_DEGRADE=rule_id, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", neg_test],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0:
        return False, f"降级未被测出: {neg_test}"
    return True, neg_test


def retire(change, r_id, rule_id, by, reason, registry_path=None, rules_path=None):
    """门控退役：须签发人/理由非空、quiet_runs>=3 且降级负例回放仍红。"""
    lines = []
    if not (r_id and str(r_id).strip() and rule_id and str(rule_id).strip()
            and by and str(by).strip() and reason and str(reason).strip()):
        bad = fail(lines, "antipattern:退役需要非空的 r_id/rule_id/by/reason", "antipattern:退役参数缺失")
        return (1 if bad else 0), lines

    change_abs = os.path.abspath(change)
    report_path = os.path.join(change_abs, "acceptance", "anti-patterns.tsv")
    records = _read_anti_patterns_tsv(report_path)
    latest = None
    for rec in records:
        if rec["r_id"] == r_id and rec["rule_id"] == rule_id:
            latest = rec

    quiet_runs = 0
    if latest is not None:
        try:
            quiet_runs = int(latest["quiet_runs"])
        except ValueError:
            quiet_runs = 0
    if latest is None or quiet_runs < 3:
        bad = fail(
            lines,
            f"antipattern:静默期不足 {r_id} {rule_id} quiet_runs={quiet_runs} (<3)",
            "antipattern:静默期不足",
        )
        return (1 if bad else 0), lines

    passed, detail = _verify_negative_test(rule_id, rules_path)
    if not passed:
        bad = fail(
            lines,
            f"antipattern:退役负例失效 {r_id} {rule_id}（{detail}）",
            "antipattern:退役负例失效",
        )
        return (1 if bad else 0), lines

    retire_path = os.path.join(change_abs, "acceptance", "anti-patterns-retire.tsv")
    os.makedirs(os.path.dirname(retire_path), exist_ok=True)
    need_header = (not os.path.isfile(retire_path)) or os.path.getsize(retire_path) == 0
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(retire_path, "a", encoding="utf-8") as handle:
        if need_header:
            handle.write("\t".join(RETIRE_HEAD) + "\n")
        handle.write("\t".join([
            ts,
            os.path.basename(change_abs),
            r_id,
            rule_id,
            str(by).strip(),
            str(reason).strip(),
            str(quiet_runs),
        ]) + "\n")

    ok(lines, f"antipattern:退役放行 {r_id} {rule_id} by={by} ({detail})", "antipattern:退役放行")
    return 0, lines


def escalate(change, r_id, rule_id, to_target, reason):
    """门控升层：须目标面合法/理由非空且最新累计命中 >=2。"""
    lines = []
    if (not (r_id and str(r_id).strip() and rule_id and str(rule_id).strip()
             and reason and str(reason).strip())
            or to_target not in VALID_TARGETS):
        bad = fail(
            lines,
            f"antipattern:升层参数非法 to={to_target}",
            "antipattern:升层参数非法",
        )
        return (1 if bad else 0), lines

    change_abs = os.path.abspath(change)
    report_path = os.path.join(change_abs, "acceptance", "anti-patterns.tsv")
    records = _read_anti_patterns_tsv(report_path)

    latest = None
    fallback = None
    for rec in records:
        if rec["r_id"] == r_id and rec["rule_id"] == rule_id:
            latest = rec
        elif rec["r_id"] == r_id:
            fallback = rec
    chosen = latest if latest is not None else fallback

    total_hits = 0
    if chosen is not None:
        try:
            total_hits = int(chosen["total_hits"])
        except ValueError:
            total_hits = 0
    if chosen is None or total_hits < 2:
        bad = fail(
            lines,
            f"antipattern:命中不足升层 {r_id} {rule_id} total_hits={total_hits} (<2)",
            "antipattern:命中不足升层",
        )
        return (1 if bad else 0), lines

    escalate_path = os.path.join(change_abs, "acceptance", "anti-patterns-escalate.tsv")
    os.makedirs(os.path.dirname(escalate_path), exist_ok=True)
    need_header = (not os.path.isfile(escalate_path)) or os.path.getsize(escalate_path) == 0
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(escalate_path, "a", encoding="utf-8") as handle:
        if need_header:
            handle.write("\t".join(ESCALATE_HEAD) + "\n")
        handle.write("\t".join([
            ts,
            os.path.basename(change_abs),
            r_id,
            rule_id,
            to_target,
            str(reason).strip(),
            str(total_hits),
        ]) + "\n")

    ok(lines, f"antipattern:升层登记 {r_id} {rule_id} -> {to_target}", "antipattern:升层登记")
    return 0, lines


def _build_parser():
    parser = argparse.ArgumentParser(prog="antipattern.py", description="反模式注册表与完成期生命周期引擎")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cov = sub.add_parser("coverage", help="校验 R01..Rmax 注册表全覆盖")
    p_cov.add_argument("--registry", default=None)
    p_cov.add_argument("--rules", default=None)
    p_cov.add_argument("--anti-dir", default=None)

    p_diag = sub.add_parser("diagnose", help="格式化 FAIL 判决行为四要素诊断块")
    p_diag.add_argument("files", nargs="*")
    p_diag.add_argument("--registry", default=None)

    p_rep = sub.add_parser("report", help="生成或追加 acceptance/anti-patterns.tsv")
    p_rep.add_argument("change")
    p_rep.add_argument("--log", "--logs", dest="logs", action="append", default=[])
    p_rep.add_argument("--registry", default=None)
    p_rep.add_argument("--rules", default=None)
    p_rep.add_argument("--anti-dir", default=None)
    p_rep.add_argument("--name", default=None)

    p_ret = sub.add_parser("retire", help="静默期达标后退役规则")
    p_ret.add_argument("change")
    p_ret.add_argument("--r-id", "--r", dest="r_id", default="")
    p_ret.add_argument("--rule", "--rule-id", dest="rule_id", default="")
    p_ret.add_argument("--by", default="")
    p_ret.add_argument("--reason", default="")
    p_ret.add_argument("--registry", default=None)
    p_ret.add_argument("--rules", default=None)

    p_esc = sub.add_parser("escalate", help="高频反模式升层登记")
    p_esc.add_argument("change")
    p_esc.add_argument("--r-id", "--r", dest="r_id", default="")
    p_esc.add_argument("--rule", "--rule-id", dest="rule_id", default="")
    p_esc.add_argument("--to", "--to-target", dest="to_target", default="")
    p_esc.add_argument("--reason", default="")
    return parser


def main():
    parser = _build_parser()
    args = parser.parse_args()

    if args.cmd == "coverage":
        rc, lines = check_coverage(
            registry_path=args.registry, rules_path=args.rules, anti_dir=args.anti_dir
        )
        print("\n".join(lines))
        return rc

    if args.cmd == "diagnose":
        raw = []
        if not args.files:
            raw = sys.stdin.read().splitlines()
        else:
            for path in args.files:
                if path == "-":
                    raw.extend(sys.stdin.read().splitlines())
                elif not os.path.isfile(path):
                    print(f"antipattern:诊断输入不可读 {path}", file=sys.stderr)
                    return 2
                else:
                    with open(path, encoding="utf-8") as handle:
                        raw.extend(handle.read().splitlines())
        out = diagnose_lines(raw, registry_path=args.registry)
        if out:
            print("\n".join(out))
        return 0

    if args.cmd == "report":
        rc, lines, _digest = report(
            args.change,
            logs=args.logs,
            registry_path=args.registry,
            rules_path=args.rules,
            anti_dir=args.anti_dir,
            name=args.name,
        )
        print("\n".join(lines))
        return rc

    if args.cmd == "retire":
        rc, lines = retire(
            args.change,
            args.r_id,
            args.rule_id,
            args.by,
            args.reason,
            registry_path=args.registry,
            rules_path=args.rules,
        )
        print("\n".join(lines))
        return rc

    if args.cmd == "escalate":
        rc, lines = escalate(
            args.change,
            args.r_id,
            args.rule_id,
            args.to_target,
            args.reason,
        )
        print("\n".join(lines))
        return rc

    return 2


if __name__ == "__main__":
    sys.exit(main())
