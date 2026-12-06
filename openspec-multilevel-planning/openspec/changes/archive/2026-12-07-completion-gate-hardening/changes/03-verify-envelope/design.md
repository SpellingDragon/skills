# Design: 03-verify-envelope

## 口径

- 轮次报告字段：`envelope: <路径> sha256=<hex>`。解析取末段 `sha256=` 前缀的十六进制串为期望哈希；其余部分仍按「变更目录/报告目录/原样」三基准解析路径（既有 [C9] 口径）。
- 校验：`verify f` 对命中的包络文件计算 SHA-256，与期望不等或字段缺哈希即判 `verify:包络哈希不符`（同一规则号覆盖缺失与不等两类消息）；`s5` 阶段同判（统一口径，不留阶段差异）。
- 兼容：既有归档轮次无哈希字段——verify 不对归档变更复跑，无需兼容分支；本变更起的新轮次必须带哈希。

## 测试写法约束

- `test_verify_accepts_hashed_envelope`：夹具报告带正确哈希，期望 exit 0。
- `test_verify_rejects_envelope_hash_mismatch`（负例）：包络文件改一字节（或报告哈希写错），期望判红并点名哈希不符。
- 负例供 checkcov 击杀新规则（verify:包络哈希不符）。
- 不得改动 `tests/test_verify.py` 既有 REPORT/ENVELOPE 常量的语义——`tests/test_completion.py` 的 V1 锚依赖其 envelope 行原文做替换；新夹具用新增常量。
