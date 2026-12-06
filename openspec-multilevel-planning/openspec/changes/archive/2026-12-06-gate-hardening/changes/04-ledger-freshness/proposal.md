# Proposal: 04-ledger-freshness — 台账凭据的树哈希与复跑

## 边界与依赖

- 依赖：无（基线 a11f837）。
- 被依赖方：`sub` 门（`validate.sh` 调 `leaf.py guard`）。
- 接口面：`leaf.main`，子命令集不变；guard 的行为扩展。
- 禁止事项：改 `leaf done` 的勾选条件；改 `LEAF` 与 `command_of`。

## 症状

- T6 叶勾选后提交新的代码改动，`leaf guard` 仍报“已勾叶均有凭据”。手写一行通过的凭据同样不会被识破。

## 范围

`scripts/leaf.py`、`tests/test_freshness.py`。
