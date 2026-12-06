#!/usr/bin/env python3
"""判决出口（⚙ verdict）：检查器的每条 PASS 与 FAIL 都经这里。

规则号是消息里最后一个格式占位之后的定串。环境变量 OSMP_DEGRADE=<规则号> 非空且
出现在消息里时，该判决被降级为通过；checkcov 用它在子进程里做降级变异。
"""
import os


def ok(lines, msg):
    lines.append("PASS " + msg)
    return 0


def fail(lines, msg):
    target = os.environ.get("OSMP_DEGRADE", "")
    if target and target in msg:
        return ok(lines, msg + "（降级放行）")
    lines.append("FAIL " + msg)
    return 1
