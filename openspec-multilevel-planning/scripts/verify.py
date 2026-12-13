#!/usr/bin/env python3
"""独立验证报告检查器（⚙ verify）：报告结构 + 报告指向的独立包络文件。

用法: verify.py <change-dir> <s5|f>

报告: <change>/acceptance/verification/round-N.md（N 递增；逐字落盘子代理报告）。
解析: 按 `^键:` 行切块，键行之后的各行归该块，故与字段出现顺序无关；
      markdown 标题行（`^#{1,6}\\s`）结束当前块，该行及其后内容不归任何块，直到下一个键行。
每轮必备: verifier（含“独立”与“实施者”）、scope、inputs、not-given、commands、frontier、
          verdict；scope、inputs、not-given、verdict 非空且不含尖括号。
          commands 只查末轮：去掉围栏代码栏后，非空行须含 exit。
末轮另需: envelope 指向存在且可解析的包络（⚙ envelope），指针形如「<路径> sha256=<hex>」：
          末段 sha256= 前缀的十六进制串为期望哈希，其余部分依次按变更目录、报告所在目录、
          指针原样（绝对路径）三个基准解析，取首个存在的文件；五键齐全（invariants 非空才算齐全），
          每条不变量在报告或包络里有非空的凭据行；observations 非空且不含尖括号；
          convergence 含 envelope-covered、prior-root-causes、frontier、observations 四键。
          包络内容的 SHA-256 与期望不等、或指针末段缺哈希，判「verify:包络哈希不符」（视同包络不可读）。
f 阶段末轮: frontier 为“空”、verdict 为“放行”、convergence 四值依次 yes/closed/empty/disposed。
s5 阶段允许无报告；有报告只查结构（含末轮包络与其内容哈希，与 f 同判）。
判定经 verdict.py 的 fail 与 ok，每条判决带显式规则号「verify:<短名>」并入 rules.tsv；
任一 FAIL 落 exit 1，用法错误 exit 2。
"""
import glob
import hashlib
import os
import re
import sys

import envelope
from verdict import fail, ok

BASE = ("verifier", "scope", "inputs", "not-given", "commands", "frontier", "verdict")
LATEST = ("envelope", "observations", "convergence")
LEGACY = ("audit-envelope",)  # 内联包络时代的字段，只作分块界标
OPTIONAL = ("completion",)
ENVELOPE_KEYS = ("changed", "invariants", "exclusions", "probe-budget", "stop")
CONVERGENCE = ("envelope-covered", "prior-root-causes", "frontier", "observations")
SETTLED = ("yes", "closed", "empty", "disposed")
FIELD = re.compile(r"^([A-Za-z][A-Za-z0-9-]*)\s*:\s*(.*)$")
FENCE = re.compile(r"^(?:```|~~~)")
HEADING = re.compile(r"^#{1,6}\s")
EVIDENCE = re.compile(r"^(?:-\s+)?([A-Za-z][A-Za-z0-9]*)\s*[:：]\s*(.*)$")
ROUND = re.compile(r"round-(\d+)\.md$")
TAG = "sha256="


def blocks(text):
    """按 `键:` 行切块 → {键: [键行余文, 块内各行]}；同名键取首个。

    标题行结束当前块：该行及其后内容不归任何块，直到下一个键行。
    """
    fields, current = {}, None
    for line in text.split("\n"):
        if HEADING.match(line):
            current = None
            continue
        match = FIELD.match(line)
        key = match.group(1) if match else ""
        if key in BASE + LATEST + LEGACY + OPTIONAL:
            current = key
            fields.setdefault(key, [match.group(2)])
        elif current:
            fields[current].append(line)
    return fields


def head(fields, key):
    """键行冒号之后的文本。"""
    return fields[key][0].strip()


def first_value(fields, key):
    """键同行非空取之，否则取块内第一个非空行。"""
    value = head(fields, key)
    if value:
        return value
    for line in fields[key][1:]:
        if line.strip():
            return line.strip()
    return ""


def evidence(text):
    """顶层凭据行 `- 编号: 文字` 或 `编号：文字` → {编号: 文字}。"""
    found = {}
    for line in text.split("\n"):
        match = EVIDENCE.match(line)
        if match and match.group(1) not in BASE + LATEST + LEGACY + ENVELOPE_KEYS + OPTIONAL:
            found.setdefault(match.group(1), match.group(2).strip())
    return found


def convergence_of(text):
    """`键=值;键=值` 形式的收敛记录 → 字典。"""
    values = {}
    for item in re.split(r"[;；]", text):
        key, sep, value = item.strip().partition("=")
        if sep:
            values[key.strip()] = value.strip()
    return values


def rounds_of(change):
    """[(轮次号, 路径)]，按轮次号升序；非 round-N.md 的文件不计。"""
    found = []
    for path in glob.glob(os.path.join(change, "acceptance", "verification", "round-*.md")):
        match = ROUND.search(os.path.basename(path))
        if match:
            found.append((int(match.group(1)), path))
    return sorted(found)


def judge_commands(lines, fields, num):
    """末轮 commands：去围栏代码栏后非空行须含 exit。"""
    rows = [line for line in fields["commands"]
            if line.strip() and not FENCE.match(line.strip())]
    if not rows:
        return fail(lines, f"verify:r{num} commands 无条目", "verify:命令无条目")
    missing = [line for line in rows if "exit" not in line]
    if missing:
        return fail(lines, f"verify:r{num} commands 有 {len(missing)} 行缺 exit",
                    "verify:命令缺exit")
    return ok(lines, f"verify:r{num} commands 均记 exit", "verify:命令均记exit")


def judge_envelope(lines, found, report_evidence, num):
    """五键齐全（invariants 非空才算齐全）、每条不变量有非空凭据。"""
    bad = 0
    absent = [key for key in ("changed", "exclusions", "probe-budget", "stop")
              if not found[key].strip()]
    numbers = list(found["invariants"])
    if not numbers:
        absent.append("invariants")
    if absent:
        bad += fail(lines, f"verify:r{num} 包络缺键 {','.join(absent)}", "verify:包络缺键")
    else:
        ok(lines, f"verify:r{num} 包络五键齐全", "verify:包络五键齐全")
    if numbers:
        uncovered = [number for number in numbers
                     if not (found["evidence"].get(number, "").strip()
                             or report_evidence.get(number, "").strip())]
        if uncovered:
            bad += fail(lines, f"verify:r{num} 不变量无凭据 {','.join(uncovered)}",
                        "verify:不变量无凭据")
        else:
            ok(lines, f"verify:r{num} 不变量均有凭据 {len(numbers)} 条",
               "verify:不变量均有凭据")
    return bad


def envelope_paths(change, report_path, ref):
    """包络指针的候选路径：变更目录、报告所在目录、指针原样；去重保序。"""
    paths = []
    for base in (change, os.path.dirname(report_path), ""):
        path = os.path.join(base, ref) if base else ref
        if path not in paths:
            paths.append(path)
    return paths


def pointer_of(ref):
    """包络指针 `<路径> sha256=<hex>` → (路径, 期望哈希)；末段无 sha256= 时期望哈希为空串。"""
    parts = ref.rsplit(None, 1)
    if len(parts) == 2 and parts[1].startswith(TAG):
        return parts[0], parts[1][len(TAG):]
    return ref, ""


def judge_hash(lines, path, expected, num):
    """包络内容哈希：指针缺哈希或与文件内容不等判「包络哈希不符」，同一规则号覆盖两类消息。"""
    try:
        with open(path, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        digest = ""
    shown = digest or "不可读"
    if not expected:
        return fail(lines, f"verify:r{num} 包络哈希不符：指针缺 sha256= 绑定（实算 {shown}）",
                    "verify:包络哈希不符")
    if expected.lower() != digest:
        return fail(lines, f"verify:r{num} 包络哈希不符：期望 {expected} 实算 {shown}",
                    "verify:包络哈希不符")
    return ok(lines, f"verify:r{num} 包络哈希相符 {digest[:12]}", "verify:包络哈希相符")


def judge_latest(lines, fields, text, num, change, report_path):
    """末轮另需：包络文件、observations、convergence。"""
    bad = 0
    if "envelope" in fields:
        ref = head(fields, "envelope")
        if not ref:
            bad += fail(lines, f"verify:r{num} envelope 为空", "verify:包络指针为空")
        else:
            pointer, expected = pointer_of(ref)
            paths = envelope_paths(change, report_path, pointer)
            path = next((item for item in paths if os.path.isfile(item)), "")
            found = envelope.parse(path) if path else None
            if found is None:
                bad += fail(lines, f"verify:r{num} 包络不可读 {ref}（尝试 {len(paths)} 个基准）",
                            "verify:包络不可读")
            else:
                bad += judge_hash(lines, path, expected, num)
                bad += judge_envelope(lines, found, evidence(text), num)
    if "observations" in fields:
        value = first_value(fields, "observations")
        if not value or "<" in value or ">" in value:
            bad += fail(lines, f"verify:r{num} observations 为空或占位符",
                        "verify:observations缺失")
        else:
            ok(lines, f"verify:r{num} observations 已记录", "verify:observations已记录")
    if "convergence" in fields:
        values = convergence_of(head(fields, "convergence"))
        missing = [key for key in CONVERGENCE if not values.get(key)]
        if missing:
            bad += fail(lines, f"verify:r{num} convergence 缺非空键 {','.join(missing)}",
                        "verify:convergence缺键")
        else:
            ok(lines, f"verify:r{num} convergence 完整", "verify:convergence完整")
    return bad


def judge_settled(lines, fields, num):
    """f 阶段末轮：frontier 空、verdict 放行、收敛四值定序。"""
    bad = 0
    frontier = first_value(fields, "frontier") if "frontier" in fields else ""
    if frontier == "空":
        ok(lines, f"verify:r{num}（末轮）frontier 空", "verify:末轮frontier空")
    else:
        bad += fail(lines, f"verify:r{num}（末轮）frontier 非空", "verify:末轮frontier非空")
    verdict = head(fields, "verdict") if "verdict" in fields else ""
    if verdict == "放行":
        ok(lines, f"verify:r{num}（末轮）verdict 放行", "verify:末轮verdict放行")
    else:
        bad += fail(lines, f"verify:r{num}（末轮）verdict 非放行", "verify:末轮verdict非放行")
    values = convergence_of(head(fields, "convergence")) if "convergence" in fields else {}
    wrong = [f"{key}={values.get(key, '')}" for key, settled in zip(CONVERGENCE, SETTLED)
             if values.get(key) != settled]
    if wrong:
        bad += fail(lines, f"verify:r{num}（末轮）收敛条件未满足 {','.join(wrong)}",
                    "verify:末轮收敛未满足")
    else:
        ok(lines, f"verify:r{num}（末轮）收敛条件满足", "verify:末轮收敛满足")
    return bad


def judge_completion(lines, fields, num, change, report_path):
    """f 阶段启用完成期报告时，校验 completion 指针、内容 SHA-256 与本变更记录。"""
    enabled = (
        "completion" in fields
        or os.path.isfile(os.path.join(change, "plan.json"))
        or os.path.isfile(os.path.join(change, "plan.yaml"))
        or os.path.isfile(os.path.join(change, "acceptance", "anti-patterns.tsv"))
    )
    if not enabled:
        return 0
    ref = head(fields, "completion") if "completion" in fields else ""
    if not ref:
        return fail(lines, f"verify:r{num} 缺 completion 完成报告指针", "verify:完成报告缺失")
    pointer, expected = pointer_of(ref)
    paths = envelope_paths(change, report_path, pointer)
    path = next((item for item in paths if os.path.isfile(item)), "")
    if not path:
        return fail(lines, f"verify:r{num} 完成报告文件不存在 {pointer}", "verify:完成报告缺失")
    bad = 0
    with open(path, "rb") as handle:
        raw = handle.read()
    digest = hashlib.sha256(raw).hexdigest()
    if not expected or expected.lower() != digest:
        bad += fail(
            lines,
            f"verify:r{num} 完成报告哈希不符：期望 {expected or '缺失'} 实算 {digest}",
            "verify:完成报告哈希不符",
        )
    change_name = os.path.basename(os.path.abspath(change))
    has_change = False
    for row_line in raw.decode("utf-8", errors="replace").splitlines():
        if not row_line.strip() or row_line.lstrip().startswith("#"):
            continue
        cells = [cell.strip() for cell in row_line.split("\t")]
        if len(cells) >= 2 and cells[0] == "time" and cells[1] == "change":
            continue
        if len(cells) >= 2 and (
            cells[1] == change_name
            or os.path.basename(cells[1].rstrip("/")) == change_name
        ):
            has_change = True
            break
    if not has_change:
        bad += fail(
            lines,
            f"verify:r{num} 完成报告缺本变更 {change_name}",
            "verify:完成报告缺本变更",
        )
    if bad == 0:
        ok(lines, f"verify:r{num} 完成报告有效 {digest[:12]}", "verify:完成报告有效")
    return bad


def judge_round(lines, text, num, latest, phase, change, report_path):
    """一轮报告的 FAIL 条数。"""
    bad = 0
    fields = blocks(text)
    for key in (BASE + LATEST if latest else BASE):
        if key in fields:
            ok(lines, f"verify:r{num} 有字段 {key}", "verify:字段在场")
        else:
            bad += fail(lines, f"verify:r{num} 缺字段 {key}", "verify:缺字段")
    if "verifier" in fields:
        verifier = head(fields, "verifier")
        if "独立" in verifier and "实施者" in verifier:
            ok(lines, f"verify:r{num} verifier 独立", "verify:verifier独立")
        else:
            bad += fail(lines, f"verify:r{num} verifier 缺“独立”或“实施者”",
                        "verify:verifier不独立")
    for key in ("scope", "inputs", "not-given", "verdict"):
        if key not in fields:
            continue
        value = head(fields, key)
        if not value:
            bad += fail(lines, f"verify:r{num} {key} 为空", "verify:字段为空")
        elif "<" in value or ">" in value:
            bad += fail(lines, f"verify:r{num} {key} 是占位符", "verify:字段占位符")
        else:
            ok(lines, f"verify:r{num} {key} 非空", "verify:字段非空")
    if latest and "commands" in fields:
        bad += judge_commands(lines, fields, num)
    if latest:
        bad += judge_latest(lines, fields, text, num, change, report_path)
        if phase == "f":
            bad += judge_settled(lines, fields, num)
            bad += judge_completion(lines, fields, num, change, report_path)
    return bad


def main():
    if len(sys.argv) < 3:
        print("usage: verify.py <change-dir> <s5|f>")
        return 2
    change, phase = os.path.abspath(sys.argv[1]), sys.argv[2]
    if phase not in ("s5", "f"):
        print("usage: verify.py <change-dir> <s5|f>")
        return 2
    lines = []
    bad = 0
    rounds = rounds_of(change)
    if not rounds:
        if phase == "f":
            bad += fail(lines, "verify:至少一轮独立验证报告", "verify:无报告")
        else:
            ok(lines, "verify:s5 阶段无报告亦可", "verify:s5无报告")
        print("\n".join(lines))
        return 1 if bad else 0
    numbers = [number for number, _ in rounds]
    if len(numbers) != len(set(numbers)):
        bad += fail(lines, "verify:轮次编号重复", "verify:轮次重复")
    else:
        ok(lines, "verify:轮次编号唯一", "verify:轮次唯一")
    latest = numbers[-1]
    for number, path in rounds:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        bad += judge_round(lines, text, number, number == latest, phase, change, path)
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
