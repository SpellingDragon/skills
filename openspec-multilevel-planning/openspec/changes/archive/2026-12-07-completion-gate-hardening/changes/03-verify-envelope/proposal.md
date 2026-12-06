# Proposal: 03-verify-envelope

## 边界与依赖

- 依赖：01-leaf-gate 入主干（同改 scripts/rules.tsv，须串行）。
- 被依赖方：04-replay-suite。
- 接口面：`verify.judge_latest` 的包络指针格式（追加 `sha256=<hex>` 绑定）。
- 禁止：改包络五键语义；把哈希校验做成可跳过的旗标。

## 现状与目标

轮次报告的 `envelope:` 只记路径，包络内容被改后 `verify f` 无从检出（用户原话「给 verify 的包络加内容哈希」；探针 T4）。目标：轮次报告的包络指针带 `sha256=<hex>` 内容绑定，`verify f` 计算并比对，缺失或不等即判不可读。
