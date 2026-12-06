#!/usr/bin/env python3
"""独立验证报告检查器（⚙ verify）：报告结构 + 报告指向的独立包络文件。

用法: verify.py <change-dir> <s5|f>

报告: <change>/acceptance/verification/round-N.md（N 递增；逐字落盘子代理报告）。
解析: 按 `^键:` 行切块，键行之后的各行归该块，故与字段出现顺序无关。
每轮必备: verifier（含“独立”与“实施者”）、scope、inputs、not-given、commands、frontier、
          verdict；scope、inputs、not-given、verdict 非空且不含尖括号。
          commands 只查末轮：去掉围栏代码栏后，非空行须含 exit。
末轮另需: envelope 指向存在且可解析的包络（⚙ envelope），五键齐全（invariants 非空才算齐全），
          每条不变量在报告或包络里有非空的凭据行；observations 非空且不含尖括号；
          convergence 含 envelope-covered、prior-root-causes、frontier、observations 四键。
f 阶段末轮: frontier 为“空”、verdict 为“放行”、convergence 四值依次 yes/closed/empty/disposed。
s5 阶段允许无报告；有报告只查结构。
判定经 verdict.py 的 fail 与 ok；任一 FAIL 落 exit 1，用法错误 exit 2。
"""
import glob
import os
import re
import sys

import envelope
from verdict import fail, ok

BASE = ("verifier", "scope", "inputs", "not-given", "commands", "frontier", "verdict")
LATEST = ("envelope", "observations", "convergence")
LEGACY = ("audit-envelope",)  # 内联包络时代的字段，只作分块界标
ENVELOPE_KEYS = ("changed", "invariants", "exclusions", "probe-budget", "stop")
CONVERGENCE = ("envelope-covered", "prior-root-causes", "frontier", "observations")
SETTLED = ("yes", "closed", "empty", "disposed")
FIELD = re.compile(r"^([A-Za-z][A-Za-z0-9-]*)\s*:\s*(.*)$")
FENCE = re.compile(r"^(?:```|~~~)")
EVIDENCE = re.compile(r"^(?:-\s+)?([A-Za-z][A-Za-z0-9]*)\s*[:：]\s*(.*)$")
ROUND = re.compile(r"round-(\d+)\.md$")


def blocks(text):
    """按 `键:` 行切块 → {键: [键行余文, 块内各行]}；同名键取首个。"""
    fields, current = {}, None
    for line in text.split("\n"):
        match = FIELD.match(line)
        key = match.group(1) if match else ""
        if key in BASE + LATEST + LEGACY:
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
        if match and match.group(1) not in BASE + LATEST + LEGACY + ENVELOPE_KEYS:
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
        return fail(lines, f"verify:r{num} commands 无条目")
    missing = [line for line in rows if "exit" not in line]
    if missing:
        return fail(lines, f"verify:r{num} commands 有 {len(missing)} 行缺 exit")
    return ok(lines, f"verify:r{num} commands 均记 exit")


def judge_envelope(lines, found, report_evidence, num):
    """五键齐全（invariants 非空才算齐全）、每条不变量有非空凭据。"""
    bad = 0
    absent = [key for key in ("changed", "exclusions", "probe-budget", "stop")
              if not found[key].strip()]
    numbers = list(found["invariants"])
    if not numbers:
        absent.append("invariants")
    if absent:
        bad += fail(lines, f"verify:r{num} 包络缺键 {','.join(absent)}")
    else:
        ok(lines, f"verify:r{num} 包络五键齐全")
    if numbers:
        uncovered = [number for number in numbers
                     if not (found["evidence"].get(number, "").strip()
                             or report_evidence.get(number, "").strip())]
        if uncovered:
            bad += fail(lines, f"verify:r{num} 不变量无凭据 {','.join(uncovered)}")
        else:
            ok(lines, f"verify:r{num} 不变量均有凭据 {len(numbers)} 条")
    return bad


def judge_latest(lines, fields, text, num, change):
    """末轮另需：包络文件、observations、convergence。"""
    bad = 0
    if "envelope" in fields:
        ref = head(fields, "envelope")
        if not ref:
            bad += fail(lines, f"verify:r{num} envelope 为空")
        else:
            path = ref if os.path.isabs(ref) else os.path.join(change, ref)
            found = envelope.parse(path)
            if found is None:
                bad += fail(lines, f"verify:r{num} 包络不可读 {ref}")
            else:
                bad += judge_envelope(lines, found, evidence(text), num)
    if "observations" in fields:
        value = first_value(fields, "observations")
        if not value or "<" in value or ">" in value:
            bad += fail(lines, f"verify:r{num} observations 为空或占位符")
        else:
            ok(lines, f"verify:r{num} observations 已记录")
    if "convergence" in fields:
        values = convergence_of(head(fields, "convergence"))
        missing = [key for key in CONVERGENCE if not values.get(key)]
        if missing:
            bad += fail(lines, f"verify:r{num} convergence 缺非空键 {','.join(missing)}")
        else:
            ok(lines, f"verify:r{num} convergence 完整")
    return bad


def judge_settled(lines, fields, num):
    """f 阶段末轮：frontier 空、verdict 放行、收敛四值定序。"""
    bad = 0
    frontier = first_value(fields, "frontier") if "frontier" in fields else ""
    if frontier == "空":
        ok(lines, f"verify:r{num}（末轮）frontier 空")
    else:
        bad += fail(lines, f"verify:r{num}（末轮）frontier 非空")
    verdict = head(fields, "verdict") if "verdict" in fields else ""
    if verdict == "放行":
        ok(lines, f"verify:r{num}（末轮）verdict 放行")
    else:
        bad += fail(lines, f"verify:r{num}（末轮）verdict 非放行")
    values = convergence_of(head(fields, "convergence")) if "convergence" in fields else {}
    wrong = [f"{key}={values.get(key, '')}" for key, settled in zip(CONVERGENCE, SETTLED)
             if values.get(key) != settled]
    if wrong:
        bad += fail(lines, f"verify:r{num}（末轮）收敛条件未满足 {','.join(wrong)}")
    else:
        ok(lines, f"verify:r{num}（末轮）收敛条件满足")
    return bad


def judge_round(lines, text, num, latest, phase, change):
    """一轮报告的 FAIL 条数。"""
    bad = 0
    fields = blocks(text)
    for key in (BASE + LATEST if latest else BASE):
        if key in fields:
            ok(lines, f"verify:r{num} 有字段 {key}")
        else:
            bad += fail(lines, f"verify:r{num} 缺字段 {key}")
    if "verifier" in fields:
        verifier = head(fields, "verifier")
        if "独立" in verifier and "实施者" in verifier:
            ok(lines, f"verify:r{num} verifier 独立")
        else:
            bad += fail(lines, f"verify:r{num} verifier 缺“独立”或“实施者”")
    for key in ("scope", "inputs", "not-given", "verdict"):
        if key not in fields:
            continue
        value = head(fields, key)
        if not value:
            bad += fail(lines, f"verify:r{num} {key} 为空")
        elif "<" in value or ">" in value:
            bad += fail(lines, f"verify:r{num} {key} 是占位符")
        else:
            ok(lines, f"verify:r{num} {key} 非空")
    if latest and "commands" in fields:
        bad += judge_commands(lines, fields, num)
    if latest:
        bad += judge_latest(lines, fields, text, num, change)
        if phase == "f":
            bad += judge_settled(lines, fields, num)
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
            bad += fail(lines, "verify:至少一轮独立验证报告")
        else:
            ok(lines, "verify:s5 阶段无报告亦可")
        print("\n".join(lines))
        return 1 if bad else 0
    numbers = [number for number, _ in rounds]
    if len(numbers) != len(set(numbers)):
        bad += fail(lines, "verify:轮次编号重复")
    else:
        ok(lines, "verify:轮次编号唯一")
    latest = numbers[-1]
    for number, path in rounds:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        bad += judge_round(lines, text, number, number == latest, phase, change)
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
