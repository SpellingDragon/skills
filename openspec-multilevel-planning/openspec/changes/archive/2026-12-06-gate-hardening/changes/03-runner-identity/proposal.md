# Proposal: 03-runner-identity — 运行器身份绑定

## 边界与依赖

- 依赖：无（基线 a11f837）。
- 被依赖方：02-anchor-rules（只读 `runner.split_chain` 与 `runner.kind_of`）、`claims.py`（调 `runner.run_claim`）。
- 接口面：`runner.run_claim(command, test, cwd)` 签名不变；`runner.split_chain`、`runner.kind_of` 签名不变。
- 禁止事项：改事件解析口径（`events`、`runner_events`、`go_events` 不动）；改点名匹配口径（`matches`、`hits` 不动）。

## 症状

- T5 把伪造的运行器用 PATH 前置，其输出被完全采信：`passed=1`，声明核对通过，无告警。现有测试正是用这一手法造夹具。

## 范围

`scripts/runner.py`、`tests/test_runner.py`。
