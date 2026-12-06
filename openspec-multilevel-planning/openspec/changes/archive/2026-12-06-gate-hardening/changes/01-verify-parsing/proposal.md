# Proposal: 01-verify-parsing — verify 解析消误伤

## 边界与依赖

- 依赖：无（基线 a11f837）。
- 被依赖方：05-verdict-registry（其登记以本域落地后的 `verify.py` 为准）。
- 接口面：`verify.main`，签名不变。
- 禁止事项：改包络五键与逐条凭据要求；改 `envelope.py`。

## 症状

- T1 包络指针写作与报告同目录的相对路径，判“包络不可读”。
- T2 命令块后紧跟 markdown 标题，判“有 2 行缺 exit”。

## 范围

`scripts/verify.py`、`tests/test_verify.py`。
