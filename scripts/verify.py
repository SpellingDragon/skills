#!/usr/bin/env python3
"""独立验证报告检查器（⚙ verify）。

用法: verify.py <change-dir> <s5|f>

报告: <change>/acceptance/verification/round-N.md（N 递增，Ω 逐字落盘子代理报告）。
机判字段（每轮）：
  verifier: 含“独立”（且 ≠实施者、只读的声明在同行）
  scope: / inputs: / not-given: 非空
  commands: 末轮至少一行，且每行含 exit；历史轮次保留原报告，不因旧格式阻断当前放行
  frontier: 首行；f 阶段须为“空”
  verdict: 非空；f 阶段须为“放行”
末轮另要求：audit-envelope 含 changed/invariants/exclusions/probe-budget/stop；observations 非空；convergence 含 envelope-covered/prior-root-causes/frontier/observations。
f 阶段另要求：至少 1 轮；convergence 四值依次为 yes/closed/empty/disposed。s5 阶段允许无轮（若存在则只查结构）。
"""
import glob, os, re, sys

KEYS = ("verifier", "scope", "inputs", "not-given", "commands", "frontier", "verdict")

def main():
    if len(sys.argv) < 3:
        print("usage: verify.py <change-dir> <s5|f>"); return 2
    change, phase = os.path.abspath(sys.argv[1]), sys.argv[2]
    if phase not in ("s5", "f"):
        print("usage: verify.py <change-dir> <s5|f>"); return 2
    lines, bad = [], 0
    def ok(m):
        lines.append(f"PASS {m}")
    def no(m):
        nonlocal bad; bad += 1; lines.append(f"FAIL {m}")
    rounds = sorted(glob.glob(os.path.join(change, "acceptance", "verification", "round-*.md")),
                    key=lambda p: int(re.search(r"round-(\d+)", p).group(1)))
    if not rounds:
        if phase == "f":
            no("verify:至少一轮独立验证报告")
        else:
            ok("verify:s5 阶段无报告亦可")
        print("\n".join(lines)); return 1 if bad else 0
    nums = [int(re.search(r"round-(\d+)", p).group(1)) for p in rounds]
    if len(nums) != len(set(nums)): no("verify:轮次编号唯一")
    else: ok("verify:轮次编号唯一")
    latest_keys = ("audit-envelope", "observations", "convergence")
    envelope_labels = ("changed", "invariants", "exclusions", "probe-budget", "stop")
    convergence_labels = ("envelope-covered", "prior-root-causes", "frontier", "observations")
    for path, num in zip(rounds, nums):
        text = open(path, encoding="utf-8").read()
        fields = {}
        keys = KEYS + latest_keys if num == nums[-1] else KEYS
        for key in keys:
            m = re.search(rf"^{re.escape(key)}:(.*)$", text, re.M)
            fields[key] = m.group(1).strip() if m else ""
            if m is None: no(f"verify:r{num} 缺字段 {key}")
        verifier = fields.get("verifier", "")
        if "独立" not in verifier or "实施者" not in verifier:
            no(f"verify:r{num} verifier 需含“独立”与“≠实施者”")
        else:
            ok(f"verify:r{num} verifier 独立")
        for key in ("scope", "inputs", "not-given", "verdict"):
            value = fields.get(key, "")
            if not value: no(f"verify:r{num} {key} 为空")
            elif "<" in value or ">" in value: no(f"verify:r{num} {key} 是占位符")
            else: ok(f"verify:r{num} {key} 非空")
        if num == nums[-1]:
            command_lines = re.findall(r"^\s*-\s+.*$", text[text.find("commands:"):text.find("frontier:")] if "commands:" in text and "frontier:" in text else "", re.M)
            if not command_lines:
                no(f"verify:r{num} commands 无条目")
            else:
                missing = [line for line in command_lines if "exit" not in line or "<" in line]
                if missing: no(f"verify:r{num} commands 条目缺 exit 或为占位符（{len(missing)} 条）")
                else: ok(f"verify:r{num} commands 均记 exit")
        if num == nums[-1]:
            envelope = fields.get("audit-envelope", "")
            missing = [label for label in envelope_labels
                       if not re.search(rf"(?:^|[;；]\s*){re.escape(label)}=\S", envelope)]
            if missing: no(f"verify:r{num} audit-envelope 缺非空键 {','.join(missing)}")
            else: ok(f"verify:r{num} audit-envelope 完整")
            observations = fields.get("observations", "")
            if not observations or "<" in observations or ">" in observations:
                no(f"verify:r{num} observations 为空或为占位符")
            else: ok(f"verify:r{num} observations 已记录")
            convergence = {}
            for item in re.split(r"[;；]", fields.get("convergence", "")):
                key, sep, value = item.strip().partition("=")
                if sep: convergence[key] = value.strip()
            missing = [label for label in convergence_labels if not convergence.get(label)]
            if missing: no(f"verify:r{num} convergence 缺非空键 {','.join(missing)}")
            else: ok(f"verify:r{num} convergence 完整")
            if phase == "f":
                expected = dict(zip(convergence_labels, ("yes", "closed", "empty", "disposed")))
                wrong = [f"{key}={convergence.get(key, '')}" for key, value in expected.items()
                         if convergence.get(key) != value]
                if wrong: no(f"verify:r{num}（末轮）收敛条件未满足（{','.join(wrong)}）")
                else: ok(f"verify:r{num}（末轮）收敛条件满足")
        if phase == "f" and num == nums[-1]:
            if fields.get("frontier", "") != "空": no(f"verify:r{num}（末轮）frontier 非空（{fields.get('frontier', '')[:20]}）")
            else: ok(f"verify:r{num}（末轮）frontier 空")
            if fields.get("verdict", "").strip() != "放行": no(f"verify:r{num}（末轮）verdict 非放行")
            else: ok(f"verify:r{num}（末轮）verdict 放行")
    print("\n".join(lines)); return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
