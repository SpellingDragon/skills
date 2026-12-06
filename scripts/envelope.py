#!/usr/bin/env python3
"""审核包络解析（⚙ envelope）：把派发前冻结的包络 markdown 读成字典。

包络形态（顶层键各占一行，形如 `- 键: 值`；不变量缩进一层，编号到文字）：
  - changed: 本轮的改动面
  - invariants:
    - a 一句话不变量
  - exclusions: 排除面
  - probe-budget: 探针预算
  - stop: 收敛判据
  - a：凭据文字                      # 顶层凭据行，冒号可全角可半角

parse(path) 恒返回含 changed、exclusions、probe-budget、stop（缺键为空串）、
invariants（编号 → 文字）、evidence（编号 → 文字）的字典；文件不可读返回 None。
"""
import re

KEYS = ("changed", "invariants", "exclusions", "probe-budget", "stop")
KEY_LINE = re.compile(r"^-\s+(\S+?)\s*[:：]\s*(.*)$")
SUB_LINE = re.compile(r"^\s+-\s+([A-Za-z][A-Za-z0-9]*)\s*(?:[:：]\s*|\s+)(.*)$")
NUMBER = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")


def parse(path):
    """包络 markdown → 字典；文件不可读返回 None。"""
    try:
        with open(path, encoding="utf-8") as handle:
            body = handle.read()
    except OSError:
        return None
    found = {"changed": "", "exclusions": "", "probe-budget": "", "stop": "",
             "invariants": {}, "evidence": {}}
    nested = False
    for line in body.split("\n"):
        match = KEY_LINE.match(line)
        if match:
            key, text = match.group(1), match.group(2).strip()
            nested = key == "invariants"
            if key in KEYS:
                if not nested:
                    found[key] = text
            elif NUMBER.match(key):
                found["evidence"].setdefault(key, text)
            continue
        if nested:
            sub = SUB_LINE.match(line)
            if sub:
                found["invariants"].setdefault(sub.group(1), sub.group(2).strip())
                continue
        if line.strip():
            nested = False
    return found
