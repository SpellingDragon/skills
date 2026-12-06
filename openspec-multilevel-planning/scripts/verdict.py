#!/usr/bin/env python3
"""判决出口（⚙ verdict）：检查器的每条 PASS 与 FAIL 都经这里。

规则号必填，形态「<模块>:<短名>」，同一模块内唯一；两参调用（不传规则号）直接
TypeError——消息尾回退已在 05.3 移除，不留兼容分支。输出行尾附「 [规则号]」，供
负例断言。

环境变量 OSMP_DEGRADE=<规则号> 与该判决的规则号精确相等时，该判决被降级为通过；
不再按子串匹配，否则互为子串的规则号会把别条判决一并降级。
checkcov 用它在子进程里做降级变异。
"""
import os

DEGRADE = "OSMP_DEGRADE"


def render(prefix, msg, name, note=""):
    """一行判决：前缀 + 消息 + 附注 + 行尾「 [规则号]」。"""
    return prefix + msg + note + " [" + name + "]"


def ok(lines, msg, rule):
    lines.append(render("PASS ", msg, rule))
    return 0


def fail(lines, msg, rule):
    if os.environ.get(DEGRADE, "") == rule:
        return ok(lines, msg + "（降级放行）", rule)
    lines.append(render("FAIL ", msg, rule))
    return 1
