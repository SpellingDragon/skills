# Proposal: 02-anchor-rules — 逐叶锚的两条规则

## 边界与依赖

- 依赖：03-runner-identity 入主干。本域的测试要导入 runner 模块，与 03 的写面传递闭包相交；只读 `runner.split_chain` 与 `runner.kind_of`，二者签名不变。
- 被依赖方：06-backfill-anchors（补锚结果由本域规则判形）。
- 接口面：`anchors.main`，签名不变。
- 禁止事项：判锚的语义质量；改 `leaf.py` 的 `LEAF` 与 `command_of`。

## 症状

- T3 一级清单里带 `changes/` 引用的行被判“混入叶形行”。
- T8 叶行验证命令是 `echo test_ok test_bad`，锚名齐但空转，判“锚齐”放行。

## 范围

`scripts/anchors.py`、`tests/test_anchors.py`。
