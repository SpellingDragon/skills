# Design: 01-truth-projection

safe_archify_id 对已满足 ^[a-zA-Z][a-zA-Z0-9_-]*$ 的 ID 原样保留，对含 :/#. 等符号的复合 ID 编码确定性可读前缀加短哈希后缀确保单射零碰撞；build_canonical_review_projection 统一输出 base_architecture_spec、head_architecture_spec、attention_slices（按 Stage-B 硬阻断/反例 -> 暗耦合与破坏性契约/核心边界 1-Hop 诱导子图 -> ADR 取舍 -> 时序与异常三态状态机 -> 并发波次泳道排序）、summary_buckets 与 unit_bijection_map；compute_truth_envelope 统一计算 6-Hash（缺省文件记 NONE）。

- `01.1` 触碰集：`scripts/plan_ir.py`, `tests/test_plan_ir.py`
