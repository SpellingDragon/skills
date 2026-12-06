# Proposal: 01-leaf-gate

## 边界与依赖

- 依赖：02-runner-compat 的判定（`run_claim` 的问题/事件/声明三分）。
- 被依赖方：04-replay-suite。
- 接口面：`leaf.cmd_done`、`leaf.cmd_guard`、`anchors.judge_runner`；叶行语法「验证（非测试）：」。
- 禁止：改运行器判定口径；给未标非测试的叶行开 shell 直跑后门。

## 现状与目标

`leaf done` 以 `shell=True` 直跑叶行命令（[leaf.py:169](file://$HOME/.qoder/skills/openspec-multilevel-planning/scripts/leaf.py#L169)），合成命令 `python3 -m unittest nope -v; true` 即被勾（Ω 探针实测）。目标：测试类叶行经运行器判定通过才勾/续凭据；非测试命令经叶行显式分类「验证（非测试）：」方可完成；`anchors` 的空转判据同认该分类。
